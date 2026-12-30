/** @file
 * @brief Player commands use deterministic validation. Model prose has no authority.
 */
#include "Doug.h"
#include <algorithm>
#include <regex>
#include <sstream>

namespace doug
{
using namespace std;

string lower(string s)
{
    for (char& c : s)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return s;
}

/// Arena order is part of the public create API. Map and game level are independent.
static const Row kMaps = {"aswan",  "luxor", "karnak", "heliopolis", "memphis",
                          "helwan", "giza",  "cairo",  "alexandria", "saqqara"};

Decision command(string s, const View& v)
{
    s = lower(s);
    while (!s.empty() && string(" .!?").find(s.back()) != string::npos)
        s.pop_back();
    // Strip only anchored forms. Quoted or negated commands never execute as substrings.
    static const regex polite(
        R"(^(?:(?:hey |ok |okay )?(?:can you |could you |would you mind |would you |will you |think you could )?(?:please )?)(.+?)(?:,? please)?$)");
    smatch m;
    if (regex_match(s, m, polite))
        s = m[1].str();
    if (s == "what robot are you using" || s == "which robot are you using" || s == "are you ready")
        s = "status";
    if (s == "list rooms" || s == "what rooms are available")
    {
        string list;
        for (auto& r : v.rooms)
        {
            string entry = r.at(0).get<string>() + " " + r.at(1).get<string>() + " (" + r.at(2).get<string>() + ")";
            if (list.size() + entry.size() > 470)
                break;
            list += (list.empty() ? "" : ", ") + entry;
        }
        return {"", {}, list.empty() ? "No rooms visible." : list};
    }
    if (s == "go blue" || s == "go gold" || s == "switch to blue" || s == "switch to gold" ||
        s == "join the blue team" || s == "join the gold team")
    {
        if (v.scene != "staging")
            return {"", {}, "I can change teams in staging."};
        if ((s.find("blue") != string::npos) == (v.team == "0"))
            return {"", {}, "I'm already on that team."};
        s = "switch team";
    }
    if (s == "status" || s == "where are you")
        return {"",
                {},
                v.scene + ", " + v.robot + (v.scene == "lobby" ? "" : (v.team == "0" ? ", Blue" : ", Gold")) +
                    (v.ready ? ", ready." : ".")};
    if (s == "help")
        return {"",
                {},
                "Try join me, join 3, create Aswan 5 8 0, robot Horus, switch team, ready, unready, enter, return, "
                "leave, status. Create takes map, level, seats and optional spectators."};
    if (s == "you there" || s == "are you there" || s == "ping")
        return {"", {}, "I'm here. " + command("status", v).reply};
    if (s == "ready" || s == "unready" || s == "ready up" || s == "vote to start")
        return {v.scene == "match" ? "vote" : "ready", {{"ready", s == "unready" ? "0" : "1"}}, {}};
    if (s == "switch team" || s == "switch teams" || s == "change teams" || s == "swap teams")
        return {"team", {}, {}};
    if (s == "enter" || s == "enter the arena" || s == "start" || s == "come on in" || s == "join the arena")
        return {"start", {}, {}};
    if (s == "return" || s == "return to staging" || s == "return to lobby" || s == "return to the lobby")
        return {"return", {}, {}};
    if (s == "leave" || s == "leave room" || s == "leave the room")
        return {"leave", {}, {}};
    for (string robot : {"Anubis", "Horus", "Sekhmet"})
    {
        for (string prefix : {"", "robot ", "select ", "choose ", "switch to ", "play as ", "pick ", "use "})
            if (s == prefix + lower(robot))
                return {"robot", {{"robot", robot}}, {}};
    }
    if (s == "join me" || s == "join my game" || s == "join my room" || s == "join" || s == "join my match" ||
        s == "joining my game")
    {
        if (v.partnerRoom.empty() || v.partnerRoom == "0")
            return {"", {}, "I can't see you in a room yet."};
        return {"join", {{"id", v.partnerRoom}}, {}};
    }
    static const regex join("join (?:room )?([1-9][0-9]{0,8})");
    if (regex_match(s, m, join))
        return {"join", {{"id", m[1].str()}}, {}};
    static const regex host(
        R"((?:create|host|open|creating) (?:a |an )?(?:level ([1-5]) )?([a-z]+) (?:game|room|match)(?: (?:with|for) ([2-8]) players)?(?: at level ([1-5]))?(?: (?:and|with) ([0-9]{1,2}) spectators)?)");
    if (regex_match(s, m, host))
    {
        if (m[1].matched && m[4].matched)
            return {};
        string level = m[1].matched ? m[1].str() : m[4].matched ? m[4].str() : "1";
        string seats = m[3].matched ? m[3].str() : "8";
        s = "create " + m[2].str() + " " + level + " " + seats + (m[5].matched ? " " + m[5].str() : "");
    }
    static const regex create("create ([a-z]+)(?: ([1-5])(?: ([2-8])(?: ([0-9]{1,2}))?)?)?");
    if (regex_match(s, m, create))
    {
        auto it = find(kMaps.begin(), kMaps.end(), m[1].str());
        if (it == kMaps.end())
            return {};
        Fields f = {{"title", "Doug Practice"},
                    {"level", to_string(it - kMaps.begin() + 1)},
                    {"gameLevel", m[2].matched ? m[2].str() : "1"},
                    {"cap", m[3].matched ? m[3].str() : "8"}};
        if (m[4].matched)
            f["spectatorCap"] = m[4].str();
        return {"create", f, {}};
    }
    return {};
}

Decision infer(const Model& model, Json history, const string& text, const View& v)
{
    string prompt = "You are Doug, a Duatiu AI playtester. " + model.persona +
                    " Answer the pilot in plain English, one short sentence. No emojis. "
                    "You test lobby menus, teams, chat and ready votes. No movement or combat yet. "
                    "You cannot issue actions from this conversation. Never claim you changed game state. "
                    "If asked to perform a menu task suggest typing help. Current status: " +
                    command("status", v).reply + " /no_think";
    Json messages = Json::array({{{"role", "system"}, {"content", prompt}}});
    for (auto& turn : history)
        messages.push_back(turn);
    messages.push_back({{"role", "user"}, {"content", text}});
    Json body = {{"messages", messages}, {"model", model.name}, {"temperature", 0.25}, {"max_tokens", 90}};
    Row headers = {"Content-Type: application/json"};
    if (!model.key.empty())
        headers.push_back("Authorization: Bearer " + model.key);
    auto response = Json::parse(post(model.endpoint, body.dump(), headers, model.timeout));
    auto content = response.at("choices").at(0).at("message").at("content").get<string>();
    auto end = content.find("</think>");
    if (end != string::npos)
        content.erase(0, end + 8);
    string reply = content.substr(0, content.find_last_not_of(" \n\r\t") + 1);
    for (char& c : reply)
        if (c == '\n' || c == '\r' || c == '\t')
            c = ' ';
    reply.erase(0, reply.find_first_not_of(" "));
    if (reply.empty() || reply.size() > 480 ||
        any_of(reply.begin(), reply.end(), [](unsigned char c) { return c < 32; }))
        throw runtime_error("Invalid reply");
    return {"", {}, reply};
}
} // namespace doug
