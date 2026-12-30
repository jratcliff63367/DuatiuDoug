/** @file
 * @brief Private contracts for one headless Duatiu pilot. Only the poll thread owns game credentials.
 */
#pragma once
#include <map>
#include <memory>
#include <nlohmann/json.hpp>
#include <string>
#include <vector>

namespace doug
{
using Json = nlohmann::json;                       ///< Serializable model requests and isolated memory.
using Fields = std::map<std::string, std::string>; ///< Unencoded action parameters.
using Row = std::vector<std::string>;              ///< One tagged protocol row.
using Rows = std::vector<Row>;                     ///< Ordered response including rolling chat.

/** @brief One run's cloud allowance. Only the exclusive inference worker may spend it. */
struct Allowance
{
    unsigned remaining; ///< Estimated tokens available across seats, including failed reservations.
    unsigned output;    ///< Maximum completion size requested per call.
    bool modern;        ///< Send max_completion_tokens instead of the legacy max_tokens field.
};

/** @brief Immutable worker configuration. Never copied into prompts. */
struct Model
{
    std::string endpoint;                 ///< Full chat completions URL or empty for offline controls.
    std::string name;                     ///< Provider model identifier.
    std::string key;                      ///< Optional remote bearer credential.
    std::string caFile;                   ///< Optional remote provider trust bundle. Never used for the game.
    std::string persona;                  ///< Operator-defined conversational style.
    std::shared_ptr<Allowance> allowance; ///< Null for local and offline pilots.
    int timeout = 30;                     ///< Maximum inference time in seconds.
};

/** @brief A validated menu action or plain chat response. */
struct Decision
{
    std::string action;   ///< Empty for conversation only.
    Fields fields;        ///< Whitelisted menu arguments, never credentials.
    std::string reply;    ///< Text for a conversational response.
    bool remember = true; ///< False for local notices returned by the inference worker.
};

/** @brief Latest visible game state. No tickets or private messages.
 * @details Owned by the network thread. Refresh after each accepted operation.
 */
struct View
{
    std::string name;           ///< Server-assigned guest name.
    std::string partnerRobot;   ///< Partner chassis from the visible roster, empty when absent.
    std::string scene;          ///< lobby, staging or match.
    std::string room;           ///< Current room number, zero outside a room.
    std::string team;           ///< Wire team index.
    std::string robot;          ///< Selected chassis.
    std::string partnerRoom;    ///< Visible partner's room, empty when unknown.
    Json rooms = Json::array(); ///< Public room descriptions.
    bool ready = false;         ///< Launch confirmation or match vote.
};

/** @brief Issue a bounded POST. Throws on transport or HTTP error.
 * @param url Trusted endpoint.
 * @param body Serialized payload.
 * @param headers Complete HTTP header lines for this request.
 * @param seconds Overall timeout in seconds.
 * @param caFile Optional CA bundle for this request. Empty uses platform defaults.
 * @return Body up to 1 MiB.
 */
std::string post(const std::string& url, const std::string& body, const Row& headers, int seconds,
                 const std::string& caFile = {});

/** @brief Execute a player operation without redirects.
 * @param base Validated lobby origin or derived match URL.
 * @param origin Original lobby origin used by the browser.
 * @param fields Wire parameters.
 * @return Nonempty tagged rows, including application errors.
 */
Rows request(const std::string& base, const std::string& origin, Fields fields);

/** @brief Fold ASCII pilot handles and commands.
 * @param text Input bytes.
 * @return Lowercase copy.
 */
std::string lower(std::string text);

/** @brief Interpret human menu requests independently of inference.
 * @param input Requested action in the documented vocabulary.
 * @param view Current public context.
 * @return Validated operation or empty decision for unknown input.
 */
Decision command(std::string input, const View& view);

/** @brief Retrieve an attributed quotation for a direct recall question.
 * @param input Human request, without the optional name prefix.
 * @param history Same-channel discussion in chronological order.
 * @return Quotation, explicit miss or empty for unrelated questions.
 */
std::string recall(const std::string& input, const Json& history);

/** @brief Run a single blocking inference on a worker thread.
 * @param model Configuration copied at dispatch.
 * @param history Channel-local messages.
 * @param text Current partner message.
 * @param view Public context at dispatch.
 * @return Validated response. Throws for missing or malformed output.
 */
Decision infer(const Model& model, Json history, const std::string& text, const View& view);
} // namespace doug
