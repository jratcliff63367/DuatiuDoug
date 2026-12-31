/** @file
 * @brief Validate the shared command parser without a server or model.
 */
#include "Doug.h"
#include <iostream>

/** @brief Run menu checks even in release builds.
 * @return One if an action or argument differs from the wire contract.
 */
int main()
{
    using namespace doug;
    View v;
    v.scene = "lobby";
    v.robot = "Anubis";
    v.partnerRobot = "Sekhmet";
    v.name = "Doug-2";
    if (command("What robot am I using?", v).reply.find("Sekhmet") == std::string::npos ||
        command("Which robot are you using?", v).reply.find("Anubis") == std::string::npos ||
        command("What is your name?", v).reply.find("Doug-2") == std::string::npos)
        return 1;
    Json history = Json::array({{{"role", "user"}, {"content", "My favorite arena is Luxor."}},
                                {{"role", "assistant"}, {"content", "I like Aswan."}}});
    if (recall("What did I say my favorite arena was?", history) != "You said: My favorite arena is Luxor." ||
        recall("What did you say?", history) != "I said: I like Aswan." ||
        recall("What did I say about Aswan?", history).find("can't") == std::string::npos)
        return 1;
    if (!command("join me", v).action.empty())
        return 1;
    v.partnerRoom = "17";
    if (command("join my game", v).fields.at("id") != "17")
        return 1;
    if (command("Could you please join my game?", v).action != "join")
        return 1;
    if (command("Would you mind creating an Aswan room with 4 players at level 3?", v).fields.at("gameLevel") != "3")
        return 1;
    if (command("Please switch to Horus", v).action != "robot")
        return 1;
    if (!command("What is your name?", v).action.empty() || !command("Don't join me", v).action.empty())
        return 1;
    auto room = command("create Alexandria 5 4 0", v);
    if (room.fields.at("gameLevel") != "5" || room.fields.at("level") != "9" || room.fields.at("cap") != "4" ||
        room.fields.at("spectatorCap") != "0")
        return 1;
    for (auto bad : {"create Aswan 6 4", "join -5", "ops", "agentInvite", "create Unknown", "robot Horus&role=3",
                     "poll", "chat", "disconnect", "exit"})
        if (!command(bad, v).action.empty())
            return 1;
    v.scene = "staging";
    if (command("ready", v).action != "ready" || command("Switch to Sekhmet!", v).fields.at("robot") != "Sekhmet")
        return 1;
    v.scene = "match";
    if (command("ready", v).action != "vote" || command("unready", v).fields.at("ready") != "0")
        return 1;
    std::cout << "Menu contracts passed.\n";
}
