/** @file
 * @brief Each pilot belongs to exactly one polling thread. Inference is shared across the process.
 */
#include "Doug.h"
#include <algorithm>
#include <atomic>
#include <csignal>
#include <curl/curl.h>
#include <deque>
#include <filesystem>
#include <fstream>
#include <future>
#include <iostream>
#include <regex>
#include <sys/stat.h>
#include <thread>

namespace doug
{
using namespace std;
namespace fs = std::filesystem;
static atomic_flag g_busy = ATOMIC_FLAG_INIT; ///< One shared inference in flight across every seat.
static atomic<bool> g_stop{false};            ///< Signal handler requests cooperative shutdown.

static_assert(atomic<bool>::is_always_lock_free);
static unsigned g_budget = 0; ///< Process-wide remaining hosted attempts, accessed only while holding g_busy.

/** @brief Release the inference slot on completion or failure. */
struct Slot
{
    /** @brief Publish availability after the worker has finished. */
    ~Slot()
    {
        g_busy.clear();
    }
};

/** @brief Request exit without invoking unsafe library functions.
 * @param signal Interrupt or termination signal.
 */
static void stop(int signal)
{
    (void)signal;
    g_stop = 1;
}

/** @brief Read a setting without logging secrets.
 * @param name Environment key.
 * @param fallback Used for unset variables.
 * @return Owned configuration text.
 */
static string env(const char* name, string fallback = "")
{
    auto* value = getenv(name);
    return value ? value : fallback;
}

/** @brief Runtime policy for one process. */
struct Options
{
    string origin;             ///< Validated game origin.
    string partner;            ///< Case folded human pilot.
    string memory;             ///< Private JSON store, empty disables disk.
    string invite;             ///< Consumed on the first successful admission.
    unsigned count = 1;        ///< Independent sessions on this server.
    string chatter = "social"; ///< social, directed or quiet.
    string robot;              ///< Optional initial chassis.
    string style;              ///< Profile label shown on the operator console.
    Model model;               ///< Inference provider configuration.
};

/** @brief Validate explicit provider selection and endpoint boundaries.
 * @param argc Number of arguments including program.
 * @param argv Game origin and partner pilot.
 * @return Configuration or exception before connecting.
 */
static Options configure(int argc, char** argv)
{
    Options o;
    if (argc == 5 && string(argv[3]) == "--players" && regex_match(argv[4], regex("[1-9][0-9]?")))
        o.count = stoul(argv[4]);
    else if (argc != 3)
        throw runtime_error("Usage: Doug GAME_ORIGIN PARTNER [--players N]");
    if (o.count > 32)
        throw runtime_error("This server supports at most 32 AI seats");
    o.chatter = o.count == 1 ? "social" : "directed";
    o.origin = argv[1];
    o.partner = lower(argv[2]);
    if (!regex_match(o.origin, regex(R"(^(https://[a-zA-Z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?$)")) ||
        o.partner.empty())
        throw runtime_error("Expected HTTPS origin or loopback HTTP and partner");
    o.invite = env("DUATIU_AGENT_INVITE");
    if (o.count > 1 && !o.invite.empty())
        throw runtime_error("Single-use invitations support one seat only");
    o.memory = env("DOUG_MEMORY", env("HOME") + "/.local/state/duatiu-doug/history.json");
    auto provider = env("DOUG_PROVIDER", "local");
    auto& m = o.model;
    m.persona = env("DOUG_PERSONA", "Friendly, curious, with dry humor. Talk like a playtester.");
    if (m.persona.size() > 320)
        throw runtime_error("Keep DOUG_PERSONA within 320 bytes");
    if (provider == "local")
    {
        auto port = env("DOUG_PORT", "18081");
        if (!regex_match(port, regex("[0-9]{1,5}")))
            throw runtime_error("Invalid DOUG_PORT");
        m.endpoint = "http://127.0.0.1:" + port + "/v1/chat/completions";
        m.name = env("DOUG_MODEL", "local");
    }
    else if (provider == "remote")
    {
        m.endpoint = env("DOUG_ENDPOINT", "https://api.openai.com/v1/chat/completions");
        m.key = env("DOUG_API_KEY");
        m.caFile = env("DOUG_CA_FILE");
        auto limit = env("DOUG_REMOTE_LIMIT", "50");
        if (!regex_match(limit, regex("[1-9][0-9]{0,4}")))
            throw runtime_error("Invalid DOUG_REMOTE_LIMIT");
        g_budget = stoul(limit);
        auto tokens = env("DOUG_TOKEN_LIMIT", "10000");
        auto output = env("DOUG_REPLY_TOKENS", "48");
        auto format = env("DOUG_FORMAT", m.endpoint.find("https://api.openai.com/") == 0 ? "modern" : "legacy");
        if (!regex_match(tokens, regex("0|[1-9][0-9]{0,8}")) || !regex_match(output, regex("[1-9][0-9]{0,2}")) ||
            stoul(output) > 256 || (format != "modern" && format != "legacy"))
            throw runtime_error("Invalid DOUG_TOKEN_LIMIT, DOUG_REPLY_TOKENS or DOUG_FORMAT");
        m.allowance =
            make_shared<Allowance>(Allowance{unsigned(stoul(tokens)), unsigned(stoul(output)), format == "modern"});
        m.name = env("DOUG_MODEL");
        if (!regex_match(m.endpoint, regex("https://[A-Za-z0-9.-]+(:[0-9]+)?/[a-zA-Z0-9_./-]+")) || m.key.empty() ||
            m.name.empty() || m.key.find_first_of("\r\n") != string::npos)
            throw runtime_error("Remote requires HTTPS endpoint, DOUG_MODEL and DOUG_API_KEY");
        cerr << "Remote inference enabled. Partner messages and pilot status may incur charges.\n";
    }
    else if (provider != "offline")
        throw runtime_error("Unknown DOUG_PROVIDER");
    return o;
}

/** @brief Expand a repeating operator lineup before connecting.
 * @param base Validated process settings.
 * @return Per-seat policies. Fail closed before any connection on an invalid profile.
 */
static vector<Options> lineup(const Options& base)
{
    Json profiles = Json::array({Json::object()});
    string path = env("DOUG_PROFILES");
    if (!path.empty())
    {
        ifstream in(path);
        if (!in)
            throw runtime_error("Cannot read DOUG_PROFILES");
        in >> profiles;
        if (!profiles.is_array() || profiles.empty())
            throw runtime_error("Profiles must be a nonempty array");
    }
    vector<Options> seats;
    for (unsigned i = 0; i < base.count; ++i)
    {
        Options p = base;
        const auto& profile = profiles.at(i % profiles.size());
        p.chatter = profile.value("chatter", p.chatter);
        p.robot = profile.value("robot", "");
        p.style = profile.value("style", "Playtester");
        p.model.persona = profile.value("persona", p.model.persona);
        if (!regex_match(p.chatter, regex("quiet|directed|social")) ||
            (!p.robot.empty() && p.robot != "Anubis" && p.robot != "Horus" && p.robot != "Sekhmet") ||
            p.model.persona.size() > 320 || p.style.size() > 48)
            throw runtime_error("Invalid chatter, robot or profile text");
        if (base.count > 1)
            p.memory.clear(); // Ephemeral handles may be reassigned in another run.
        seats.push_back(move(p));
    }
    return seats;
}

/** @brief Channel-scoped conversation window. Only direct messages survive restarts.
 * @details A separate key per origin, partner and provider prevents carrying private history into public chat.
 */
struct Memory
{
    Json turns = Json::object(); ///< Up to six complete exchanges per active channel.
    Json disk = Json::object();  ///< Private conversations keyed by origin, partner and provider.
    string file;                 ///< Optional private state path.
    string key;                  ///< DM namespace.

    /** @brief Load persisted direct messages for this partner.
     * @param o Validated client settings.
     */
    explicit Memory(const Options& o) : file(o.memory), key(Json::array({o.origin, o.partner, o.model.endpoint}).dump())
    {
        if (file.empty())
            return;
        ifstream in(file);
        if (in)
            in >> disk;
        if (disk.contains(key))
            turns["dm"] = disk.at(key);
    }

    /** @brief Clear context tied to an old seat.
     */
    void reset()
    {
        for (auto channel : {"room", "team", "all"})
            turns.erase(channel);
    }

    /** @brief Store a successfully submitted exchange, with an atomic private file replacement.
     * @param channel Wire audience.
     * @param input Partner message.
     * @param reply Submitted answer.
     */
    void remember(const string& channel, const string& input, const string& reply)
    {
        auto& h = turns[channel];
        h.push_back({{"role", "user"}, {"content", input}});
        h.push_back({{"role", "assistant"}, {"content", reply}});
        while (h.size() > 12)
            h.erase(h.begin());
        if (channel != "dm" || file.empty())
            return;
        try
        {
            disk[key] = h;
            auto parent = fs::path(file).parent_path();
            if (!parent.empty())
                fs::create_directories(parent);
            ofstream out;
            out.exceptions(ios::failbit | ios::badbit);
            out.open(file + ".new");
            out << disk.dump();
            out.close();
            fs::rename(file + ".new", file);
        }
        catch (...)
        {
            cerr << "Could not save private memory.\n";
        }
    }
};

/** @brief Partner input captured without credentials. */
struct Message
{
    string channel;     ///< Delivery channel from trusted server.
    string text;        ///< Untrusted chat text.
    bool group = false; ///< Group controls never elicit broadcast replies.
};

/** @brief One continuous guest session with a single in-flight inference. */
struct Pilot
{
    Options& opt;            ///< Longer lived operator settings.
    Memory& memory;          ///< History owned by main.
    string key;              ///< Lobby session secret.
    string name;             ///< Server-assigned pilot handle.
    string ticket;           ///< Match-only credential.
    string game;             ///< Derived same-host game endpoint.
    View view;               ///< Last completed snapshot.
    uint64_t lobbySeq = 0;   ///< Last consumed lobby delivery.
    uint64_t gameSeq = 0;    ///< Last consumed match delivery.
    deque<Message> pending;  ///< Bounded partner requests for this seat.
    future<Decision> worker; ///< Never blocks polling during inference.
    Message current;         ///< Context of the running worker.
    bool initialize = true;  ///< Select the configured chassis once per connection.
    bool obsolete = false;   ///< Discard a worker result if its audience changed.

    /** @brief Connect and consume one invitation on success.
     * @param options Process configuration.
     * @param history Partner-scoped memory.
     */
    Pilot(Options& options, Memory& history) : opt(options), memory(history)
    {
        auto row = request(opt.origin, opt.origin, {{"action", "connect"}, {"invite", opt.invite}}).front();
        if (row[0] != "agent" || row.size() != 3)
            throw runtime_error(row.size() == 2 ? row[1] : "Agent admission failed");
        opt.invite.clear();
        key = row[1];
        name = row[2];
        cout << ("Connected as " + name + " for " + opt.partner + " [" + opt.style + ", " + opt.chatter + "]\n")
             << flush;
    }

    /** @brief Release the seat even after a failed poll. Server timeout covers network loss. */
    ~Pilot()
    {
        try
        {
            request(opt.origin, opt.origin, {{"action", "disconnect"}, {"key", key}});
        }
        catch (...)
        {
        }
    }

    /** @brief Process a trusted snapshot, isolating newly delivered partner messages.
     * @param rows Tagged reply starting with self.
     */
    void observe(const Rows& rows)
    {
        auto& me = rows.at(0);
        View next;
        next.name = name;
        next.room = me.at(2);
        next.team = me.at(3);
        next.robot = me.at(7);
        next.scene = !game.empty() ? "match" : next.room == "0" ? "lobby" : "staging";
        for (auto& r : rows)
        {
            if (r[0] == "pilot" && lower(r.at(1)) == opt.partner)
            {
                next.partnerRoom = r.at(2);
                next.partnerRobot = r.at(4);
            }
            if (r[0] == "room" && next.rooms.size() < 12)
                next.rooms.push_back({r.at(1), r.at(2), r.at(3)});
            if ((r[0] == "confirmed" && r.at(1) == name) || (r[0] == "vote" && r.at(1) == "1"))
                next.ready = true;
        }
        if (next.scene != view.scene || next.room != view.room || next.team != view.team)
        {
            pending.clear();
            obsolete = true;
            memory.reset();
            cout << next.scene << " room " << next.room << " team " << next.team << endl;
        }
        view = move(next);
        auto& seq = game.empty() ? lobbySeq : gameSeq;
        for (auto& r : rows)
        {
            if (r[0] != "chat" || r.size() < 6)
                continue;
            auto id = stoull(r.back());
            if (id <= seq)
                continue;
            seq = id;
            if (r.size() != 6 || lower(r[2]) != opt.partner || r[1] == "staff")
                continue;
            auto text = r[4];
            auto prefix = lower(name);
            auto folded = lower(text);
            bool group = opt.count > 1 && folded.rfind("pilots, ", 0) == 0 && r[1] != "dm";
            if (group)
            {
                text.erase(0, 8);
                auto op = command(text, view).action;
                if (op.empty() || op == "create")
                    continue;
            }
            else if (folded.compare(0, prefix.size(), prefix) == 0 && text.size() > prefix.size() &&
                     string(" ,:").find(text[prefix.size()]) != string::npos)
            {
                auto at = text.find_first_not_of(" ,:", prefix.size());
                if (at != string::npos)
                    text.erase(0, at);
            }
            else if ((!opt.model.key.empty() || opt.chatter != "social" || folded.rfind("doug,", 0) == 0 ||
                      folded.rfind("doug-", 0) == 0) &&
                     r[1] != "dm")
                continue; // Never forward unrelated group conversation to a paid endpoint.
            if (pending.size() < 8)
                pending.push_back({r[1], text, group});
            else
                cerr << "Partner queue full, message dropped.\n";
        }
    }

    /** @brief Route one action to the correct service, keeping the lobby alive in matches.
     * @param action Whitelisted verb.
     * @param fields Public parameters only.
     * @return Empty on acceptance or server rejection text.
     */
    string act(string action = "poll", Fields fields = {})
    {
        Rows rows;
        if (!game.empty())
        {
            bool control = action == "vote" || action == "return";
            Fields status = control ? fields : Fields{};
            status["ticket"] = ticket;
            status["key"] = key;
            status["action"] = control ? action : "assembly";
            auto lobby = request(opt.origin, opt.origin, status);
            if (lobby.front()[0] == "error")
            {
                if (!control)
                    throw runtime_error("Assembly lost");
                return lobby.front().at(1);
            }
            if (lobby.front()[0] != "assembly")
            {
                game.clear();
                ticket.clear();
                return act();
            }
            if (control)
            {
                action = "poll";
                fields.clear();
            }
            fields["key"] = ticket;
            fields["action"] = action;
            rows = request(game, opt.origin, fields);
            if (rows[0][0] == "finished" || rows[0][0] == "bye")
            {
                game.clear();
                ticket.clear();
                pending.clear();
                obsolete = true;
                return {};
            }
            for (auto& r : lobby)
                if (r[0] == "vote")
                    rows.push_back(r);
        }
        else
        {
            fields["key"] = key;
            fields["action"] = action;
            rows = request(opt.origin, opt.origin, fields);
        }
        auto& r = rows.at(0);
        if (r[0] == "error")
        {
            if (action == "poll" || r.at(1) == "Session expired")
                throw runtime_error(r[1]);
            return r[1];
        }
        if (r[0] == "joining")
        {
            view.scene = "joining";
            pending.clear();
            obsolete = true;
            return {};
        }
        if (r[0] == "launch")
        {
            auto port = r.at(1);
            if (!regex_match(port, regex("[0-9]{4,5}")) || stoi(port) < 1024 || stoi(port) > 65535)
                throw runtime_error("Invalid match port");
            game = opt.origin.rfind("https://", 0) == 0 ? opt.origin + "/match/" + port
                                                        : opt.origin.substr(0, opt.origin.find(':', 7)) + ":" + port;
            ticket = r.at(2);
            gameSeq = 0;
            return act();
        }
        if (r[0] != "self")
            throw runtime_error("Unexpected reply");
        observe(rows);
        return {};
    }

    /** @brief Respond only in the source channel. Do not relay private text across transitions.
     * @param msg Partner request.
     * @param d Validated decision.
     * @param conversation Store only actual model exchanges, excluding controls, errors and quotes.
     */
    void answer(Message msg, Decision d, bool conversation = false)
    {
        string reply = d.reply;
        if (!d.action.empty())
        {
            auto old = view;
            bool legal = d.action == "create" || d.action == "join"   ? view.scene == "lobby"
                         : d.action == "robot"                        ? view.scene != "match"
                         : d.action == "vote" || d.action == "return" ? view.scene == "match"
                                                                      : view.scene == "staging";
            string error = legal ? act(d.action, d.fields) : "Unavailable in " + view.scene + ".";
            if (msg.group)
            {
                if (!error.empty())
                    cerr << name << " rejected " << d.action << ": " << error << endl;
                return;
            }
            if (error.empty() && (view.scene != old.scene || view.room != old.room || old.team != view.team))
                return;
            reply = error.empty() ? "Done. " + command("status", view).reply : error;
        }
        if (reply.empty())
            return;
        auto error =
            act("chat", {{"channel", msg.channel}, {"to", msg.channel == "dm" ? opt.partner : "-"}, {"text", reply}});
        if (!error.empty())
            cerr << "Chat rejected.\n";
        else if (conversation)
            memory.remember(msg.channel, msg.text, reply);
    }

    /** @brief Run one fast control ahead of blocked conversation while preserving dialogue order. */
    void serviceControl()
    {
        for (auto it = pending.begin(); it != pending.end(); ++it)
        {
            auto fast = command(it->text, view);
            if (fast.action.empty() && fast.reply.empty())
                continue;
            auto msg = move(*it);
            pending.erase(it);
            answer(msg, fast);
            return;
        }
    }

    /** @brief Drain at most one decision per tick, never waiting for inference. */
    void tick()
    {
        if (initialize && !opt.robot.empty())
            act("robot", {{"robot", opt.robot}});
        else
            act();
        initialize = false;
        if (worker.valid())
        {
            if (worker.wait_for(0ms) != future_status::ready)
            {
                serviceControl();
                return;
            }
            Decision result;
            bool succeeded = false;
            try
            {
                result = worker.get();
                succeeded = result.remember;
            }
            catch (...)
            {
                cerr << "Inference failed. Check backend and model format.\n";
                result.reply = "I couldn't process that. Try help for menu commands.";
            }
            if (!obsolete)
                answer(current, result, succeeded);
            return;
        }
        if (pending.empty() || view.scene == "joining")
            return;
        current = move(pending.front());
        pending.pop_front();
        auto fast = command(current.text, view);
        if (!fast.reply.empty() || !fast.action.empty())
        {
            answer(current, fast);
            return;
        }
        if (current.group || opt.chatter == "quiet")
            return;
        auto history = memory.turns.value(current.channel, Json::array());
        if (auto quote = recall(current.text, history); !quote.empty())
        {
            answer(current, {"", {}, quote});
            return;
        }
        if (opt.model.endpoint.empty())
        {
            answer(current, {"", {}, "I'm in offline mode. Try help."});
            return;
        }
        // Do not create a blocked thread per waiting pilot. A busy slot defers the request.
        if (g_busy.test_and_set())
        {
            pending.push_front(move(current));
            serviceControl();
            return;
        }
        if (!opt.model.key.empty())
        {
            if (!g_budget)
            {
                g_busy.clear();
                answer(current, {"", {}, "My hosted chat limit is reached. Menu controls still work."});
                return;
            }
            --g_budget;
        }
        obsolete = false;
        try
        {
            worker = async(launch::async,
                           [model = opt.model, h = move(history), text = current.text, state = view]() mutable {
                               Slot slot;
                               return infer(model, move(h), text, state);
                           });
        }
        catch (...)
        {
            g_busy.clear();
            throw;
        }
    }
};

/** @brief One independently retrying player. Owned by one polling lane for its lifetime. */
struct Seat
{
    Options& options;                     ///< Stable entry in the operator lineup.
    Memory memory;                        ///< Conversation windows isolated per seat.
    unique_ptr<Pilot> session;            ///< Live session, absent during backoff.
    chrono::steady_clock::time_point due; ///< Staggered monotonic wake time.
    int delay = 1;                        ///< Next reconnect delay in seconds.

    /** @brief Initialize private context without starting a socket.
     * @param policy Settings owned by the process.
     * @param offset Initial staggering interval in milliseconds.
     */
    Seat(Options& policy, unsigned offset)
        : options(policy), memory(policy), due(chrono::steady_clock::now() + chrono::milliseconds(offset))
    {
    }

    /** @brief Poll at 2 Hz, skipping missed periods after slow requests. */
    void service()
    {
        auto now = chrono::steady_clock::now();
        try
        {
            if (!session)
                session = make_unique<Pilot>(options, memory);
            session->tick();
            delay = 1;
            due = max(now + 500ms, chrono::steady_clock::now() + 1ms);
        }
        catch (const exception& e)
        {
            session.reset();
            cerr << "Session interrupted: " << e.what() << ". Retry in " << delay << "s.\n";
            due = chrono::steady_clock::now() + chrono::seconds(delay);
            delay = min(30, delay * 2);
        }
    }
};

/** @brief Time-slice sessions without a sleeping thread per player.
 * @param seats Stable session storage.
 * @param first Lane index.
 * @param stride Number of polling lanes.
 */
static void serve(vector<unique_ptr<Seat>>& seats, size_t first, size_t stride)
{
    while (!g_stop)
    {
        auto next = chrono::steady_clock::now() + 500ms;
        for (size_t i = first; i < seats.size() && !g_stop; i += stride)
        {
            auto& seat = *seats[i];
            if (seat.due <= chrono::steady_clock::now())
                seat.service();
            next = min(next, seat.due);
        }
        this_thread::sleep_until(next);
    }
    for (size_t i = first; i < seats.size(); i += stride)
        seats[i]->session.reset();
}
} // namespace doug

/** @brief Start the requested pilots and retry dropped connections with bounded backoff.
 * @param argc Argument count.
 * @param argv Program, server origin and human pilot.
 * @return Zero after normal shutdown or two on configuration errors.
 */
int main(int argc, char** argv)
{
    using namespace doug;
    using namespace std;
    umask(0077);
    signal(SIGINT, stop);
    signal(SIGTERM, stop);
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK)
        return 2;
    try
    {
        auto profiles = lineup(configure(argc, argv));
        vector<unique_ptr<Seat>> seats;
        for (size_t i = 0; i < profiles.size(); ++i)
            seats.push_back(make_unique<Seat>(profiles[i], i * 500 / profiles.size()));
        size_t lanes = (seats.size() + 3) / 4;
        vector<thread> threads;
        try
        {
            for (size_t i = 1; i < lanes; ++i)
                threads.emplace_back(serve, ref(seats), i, lanes);
            serve(seats, 0, lanes);
        }
        catch (...)
        {
            g_stop = true;
            for (auto& t : threads)
                t.join();
            throw;
        }
        for (auto& t : threads)
            t.join();
    }
    catch (const exception& e)
    {
        cerr << e.what() << endl;
        return 2;
    }
    curl_global_cleanup();
}
