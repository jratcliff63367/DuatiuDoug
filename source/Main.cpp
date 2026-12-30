/** @file
 * @brief Persistent single-pilot client. The network thread alone mutates the session.
 */
#include "Doug.h"
#include <algorithm>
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
static volatile sig_atomic_t g_stop = 0; ///< Signal handler requests cooperative shutdown.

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
    string origin;  ///< Validated game origin.
    string partner; ///< Case folded human pilot.
    string memory;  ///< Private JSON store, empty disables disk.
    string invite;  ///< Consumed on the first successful admission.
    Model model;    ///< Inference provider configuration.
};

/** @brief Validate explicit provider selection and endpoint boundaries.
 * @param argc Number of arguments including program.
 * @param argv Game origin and partner pilot.
 * @return Configuration or exception before connecting.
 */
static Options configure(int argc, char** argv)
{
    if (argc != 3)
        throw runtime_error("Usage: Doug https://game.example John");
    Options o;
    o.origin = argv[1];
    o.partner = lower(argv[2]);
    if (!regex_match(o.origin, regex(R"(^(https://[a-zA-Z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?$)")) ||
        o.partner.empty())
        throw runtime_error("Expected HTTPS origin or loopback HTTP and partner");
    o.invite = env("DUATIU_AGENT_INVITE");
    o.memory = env("DOUG_MEMORY", env("HOME") + "/.local/state/duatiu-doug/history.json");
    auto provider = env("DOUG_PROVIDER", "local");
    auto& m = o.model;
    m.persona = env("DOUG_PERSONA", "Friendly, curious, with dry humor. Talk like a playtester.");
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
    string channel; ///< Delivery channel from trusted server.
    string text;    ///< Untrusted chat text.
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
        cout << "Connected as " << name << " for " << opt.partner << endl;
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
        next.room = me.at(2);
        next.team = me.at(3);
        next.robot = me.at(7);
        next.scene = !game.empty() ? "match" : next.room == "0" ? "lobby" : "staging";
        for (auto& r : rows)
        {
            if (r[0] == "pilot" && lower(r.at(1)) == opt.partner)
                next.partnerRoom = r.at(2);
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
            if (folded.compare(0, prefix.size(), prefix) == 0 && text.size() > prefix.size() &&
                string(" ,:").find(text[prefix.size()]) != string::npos)
            {
                auto at = text.find_first_not_of(" ,:", prefix.size());
                if (at != string::npos)
                    text.erase(0, at);
            }
            if (pending.size() < 8)
                pending.push_back({r[1], text});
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
     */
    void answer(Message msg, Decision d)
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
            if (error.empty() && (view.scene != old.scene || view.room != old.room || old.team != view.team))
                return;
            reply = error.empty() ? "Done. " + command("status", view).reply : error;
        }
        if (reply.empty())
            return;
        auto error =
            act("chat", {{"channel", msg.channel}, {"to", msg.channel == "dm" ? opt.partner : "-"}, {"text", reply}});
        if (error.empty())
            memory.remember(msg.channel, msg.text, reply);
        else
            cerr << "Chat rejected.\n";
    }

    /** @brief Drain at most one decision per tick, never waiting for inference. */
    void tick()
    {
        act();
        if (worker.valid())
        {
            if (worker.wait_for(0ms) != future_status::ready)
            {
                // Human controls may overtake conversation. Keep the in-flight message intact.
                for (auto it = pending.begin(); it != pending.end(); ++it)
                {
                    auto fast = command(it->text, view);
                    if (fast.action.empty() && fast.reply.empty())
                        continue;
                    auto msg = move(*it);
                    pending.erase(it);
                    answer(msg, fast);
                    break;
                }
                return;
            }
            Decision result;
            try
            {
                result = worker.get();
            }
            catch (...)
            {
                cerr << "Inference failed. Check backend and model format.\n";
                result.reply = "I couldn't process that. Try help for menu commands.";
            }
            if (!obsolete)
                answer(current, result);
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
        if (opt.model.endpoint.empty())
        {
            answer(current, {"", {}, "I'm in offline mode. Try help."});
            return;
        }
        obsolete = false;
        worker = async(launch::async, infer, opt.model, memory.turns.value(current.channel, Json::array()),
                       current.text, view);
    }
};
} // namespace doug

/** @brief Start one pilot and retry dropped connections with bounded backoff.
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
        auto opt = configure(argc, argv);
        Memory memory(opt);
        int delay = 1;
        while (!g_stop)
        {
            try
            {
                Pilot pilot(opt, memory);
                while (!g_stop)
                {
                    pilot.tick();
                    delay = 1;
                    this_thread::sleep_for(500ms);
                }
            }
            catch (const exception& e)
            {
                cerr << "Session interrupted: " << e.what() << ". Retry in " << delay << "s.\n";
                for (int i = 0; !g_stop && i < 10 * delay; ++i)
                    this_thread::sleep_for(100ms);
                delay = min(30, delay * 2);
            }
        }
    }
    catch (const exception& e)
    {
        cerr << e.what() << endl;
        return 2;
    }
    curl_global_cleanup();
}
