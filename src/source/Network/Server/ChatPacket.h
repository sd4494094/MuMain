#pragma once

#include <cstdint>
#include <optional>
#include <span>
#include <string>

namespace Network
{
struct ChatPacket
{
    std::wstring sender;
    std::wstring text;

    static std::optional<ChatPacket> Parse(std::span<const std::uint8_t> packet);
};
} // namespace Network
