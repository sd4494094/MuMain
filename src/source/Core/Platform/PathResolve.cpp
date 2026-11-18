#include "Core/Platform/PathResolve.h"

#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <string_view>

#ifndef _WIN32
#include <dirent.h>
#include <strings.h> // strcasecmp
#include <unistd.h>  // access
#endif

namespace
{
#ifndef _WIN32
// True if `dir`/`name` exists verbatim. Avoids emitting a leading "//" when
// dir is "/" or already ends in a separator.
bool EntryExists(const std::string& dir, const std::string& name)
{
    std::string full;
    if (dir.empty())
        full = name;
    else if (dir.back() == '/')
        full = dir + name;
    else
        full = dir + "/" + name;
    return ::access(full.c_str(), F_OK) == 0;
}

bool EntryExists(const std::string& path)
{
    return ::access(path.c_str(), F_OK) == 0;
}

// Scans `dir` for an entry matching `name` case-insensitively; on a match
// replaces `name` with the entry's actual spelling and returns true.
bool FindCaseInsensitive(const std::string& dir, std::string& name)
{
    DIR* directory = ::opendir(dir.empty() ? "." : dir.c_str());
    if (!directory)
        return false;
    bool found = false;
    while (const dirent* entry = ::readdir(directory))
    {
        if (::strcasecmp(entry->d_name, name.c_str()) == 0)
        {
            name = entry->d_name;
            found = true;
            break;
        }
    }
    ::closedir(directory);
    return found;
}
#else
bool EntryExists(const std::string& path)
{
    std::error_code error;
    return std::filesystem::exists(std::filesystem::path(path), error) && !error;
}
#endif

bool IsDataPath(std::string_view path)
{
    constexpr std::string_view prefix = "Data/";
    if (path.size() < prefix.size())
        return false;
    for (size_t index = 0; index < prefix.size(); ++index)
    {
        const auto actual = static_cast<unsigned char>(path[index]);
        const auto expected = static_cast<unsigned char>(prefix[index]);
        if (std::tolower(actual) != std::tolower(expected))
            return false;
    }
    return true;
}

std::string OverlayPath(const std::string& path)
{
    if (path.empty() || path.front() == '/' || !IsDataPath(path))
        return {};

    const char* overlay = std::getenv("MU_DATA_OVERLAY");
    if (overlay == nullptr || *overlay == '\0')
        return {};

    const std::string candidate = (std::filesystem::path(overlay) / path).generic_string();
    return EntryExists(candidate) ? candidate : std::string{};
}

#ifndef _WIN32
std::string ResolveCase(const std::string& path)
{
    if (EntryExists(path))
        return path;

    std::string resolved;
    size_t position = 0;
    if (!path.empty() && path[0] == '/')
    {
        resolved = "/";
        position = 1;
    }

    while (position < path.size())
    {
        const size_t separator = path.find('/', position);
        const size_t end = separator == std::string::npos ? path.size() : separator;
        std::string component = path.substr(position, end - position);

        if (!component.empty() && component != "." && component != ".." &&
            !EntryExists(resolved, component))
        {
            FindCaseInsensitive(resolved, component);
        }

        if (!resolved.empty() && resolved.back() != '/')
            resolved += '/';
        resolved += component;
        position = end + 1;
    }
    return resolved;
}
#endif
} // namespace

std::string MuResolvePath(const char* utf8Path)
{
    if (!utf8Path)
        return {};

    std::string path(utf8Path);
    for (char& character : path)
    {
        if (character == '\\')
            character = '/';
    }

    if (const std::string overlay = OverlayPath(path); !overlay.empty())
    {
#ifdef _WIN32
        return overlay;
#else
        return ResolveCase(overlay);
#endif
    }

#ifdef _WIN32
    return path;
#else
    return ResolveCase(path);
#endif
}
