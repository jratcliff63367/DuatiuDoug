/** @file
 * @brief Stateless HTTP transport. Each operation owns its curl handle and headers.
 */
#include "Doug.h"
#include <curl/curl.h>
#include <memory>
#include <sstream>

namespace doug
{
using namespace std;

/** @brief Bound memory before appending a response chunk.
 * @param bytes Chunk address.
 * @param size Element size (one for libcurl).
 * @param count Elements in the chunk.
 * @param context Destination string for this transfer.
 * @return Bytes consumed or zero to abort.
 */
static size_t append(char* bytes, size_t size, size_t count, void* context) noexcept
{
    auto& result = *static_cast<string*>(context);
    if (size != 1 || count > 1048576 - result.size())
        return 0;
    try
    {
        result.append(bytes, count);
        return count;
    }
    catch (...)
    {
        return 0;
    }
}

string post(const string& url, const string& body, const Row& headers, int seconds, const string& caFile)
{
    unique_ptr<CURL, decltype(&curl_easy_cleanup)> handle(curl_easy_init(), curl_easy_cleanup);
    auto* c = handle.get();
    if (!c)
        throw runtime_error("curl initialization failed");
    unique_ptr<curl_slist, decltype(&curl_slist_free_all)> list(nullptr, curl_slist_free_all);
    for (auto& h : headers)
    {
        auto* next = curl_slist_append(list.get(), h.c_str());
        if (!next)
            throw bad_alloc();
        list.release();
        list.reset(next);
    }
    string response;
    if (!caFile.empty() && curl_easy_setopt(c, CURLOPT_CAINFO, caFile.c_str()) != CURLE_OK)
        throw runtime_error("Cannot configure provider trust bundle");
    curl_easy_setopt(c, CURLOPT_URL, url.c_str());
    curl_easy_setopt(c, CURLOPT_NOSIGNAL, 1L);
    curl_easy_setopt(c, CURLOPT_NOPROXY, "localhost,127.0.0.1");
    curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT, 5L);
    curl_easy_setopt(c, CURLOPT_TIMEOUT, long(seconds));
    curl_easy_setopt(c, CURLOPT_HTTPHEADER, list.get());
    curl_easy_setopt(c, CURLOPT_POSTFIELDS, body.c_str());
    curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, append);
    curl_easy_setopt(c, CURLOPT_WRITEDATA, &response);
    auto result = curl_easy_perform(c);
    if (result != CURLE_OK)
        throw runtime_error(curl_easy_strerror(result));
    long code = 0;
    curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &code);
    if (code != 200)
        throw runtime_error("HTTP " + to_string(code));
    return response;
}

Rows request(const string& base, const string& origin, Fields fields)
{
    fields["op"] = "agent.v1";
    string body;
    for (auto& [k, v] : fields)
    {
        unique_ptr<char, decltype(&curl_free)> value(curl_easy_escape(nullptr, v.data(), int(v.size())), curl_free);
        if (!value)
            throw bad_alloc();
        if (!body.empty())
            body += "&";
        body += k + "=" + value.get();
    }
    istringstream response(
        post(base + "/api", body, {"Origin: " + origin, "Content-Type: application/x-www-form-urlencoded"}, 5));
    Rows rows;
    for (string line; getline(response, line);)
    {
        if (line.empty())
            continue;
        istringstream parser(line);
        Row row;
        for (string field; getline(parser, field, '\t');)
            row.push_back(field);
        if (!row.empty())
            rows.push_back(move(row));
    }
    if (rows.empty())
        throw runtime_error("Empty response");
    return rows;
}
} // namespace doug
