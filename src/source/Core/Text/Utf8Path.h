// A filesystem path from UTF-8 text. Apart from Utf8.h, which much of the game includes for its string
// conversions, so that only the files that build paths compile <filesystem> for it.
#pragma once

#include "Core/Text/Utf8.h"

#include <filesystem>
#include <string>
#include <string_view>

namespace Core::Text
{
// A path from UTF-8 text on every platform, as std::filesystem::u8path made
// it before C++20 deprecated that function.
[[nodiscard]] inline std::filesystem::path PathFromUtf8(std::string_view text)
{
    return std::filesystem::path(std::u8string(text.begin(), text.end()));
}
// Keep native Windows paths wide; POSIX filenames use the project's UTF-8
// conversion rather than the C locale used by filesystem's wide constructors.
[[nodiscard]] inline std::filesystem::path PathFromWide(const wchar_t* text)
{
#ifdef _WIN32
    return std::filesystem::path(text);
#else
    return PathFromUtf8(ToUtf8(text));
#endif
}

[[nodiscard]] inline std::wstring PathToWide(const std::filesystem::path& path)
{
#ifdef _WIN32
    return path.native();
#else
    const auto utf8 = path.u8string();
    return FromUtf8(std::string(utf8.begin(), utf8.end()));
#endif
}
} // namespace Core::Text
