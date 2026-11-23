#include "stdafx.h"
#include "Network/Server/ChatPacket.h"

#include "Core/Text/Utf8.h"
#include "Network/Server/WSclient.h"

#include <string_view>
#include <utility>

namespace
{
std::optional<std::wstring> ReadChatField(std::span<const std::uint8_t> field, std::size_t maxUnits)
{
    std::string_view bytes(reinterpret_cast<const char*>(field.data()), field.size());
    bytes = bytes.substr(0, bytes.find('\0'));
    if (!Core::Text::IsValidUtf8(bytes))
        return std::nullopt;

    std::string bounded(bytes);
    Core::Text::CutToUtf16Length(bounded, maxUnits);
    return Core::Text::FromUtf8(bounded);
}
} // namespace

std::optional<Network::ChatPacket> Network::ChatPacket::Parse(std::span<const std::uint8_t> packet)
{
    constexpr std::size_t HeaderSize = sizeof(PBMSG_HEADER);
    constexpr std::size_t SenderSize = sizeof(PCHATING::ID);
    constexpr std::size_t TextOffset = HeaderSize + SenderSize;
    if (packet.size() <= TextOffset || (packet[0] != 0xC1 && packet[0] != 0xC3) ||
        packet[1] != packet.size())
        return std::nullopt;

    auto sender = ReadChatField(packet.subspan(HeaderSize, SenderSize), MAX_USERNAME_SIZE);
    auto text = ReadChatField(packet.subspan(TextOffset), MAX_CHAT_SIZE);
    if (!sender || !text)
        return std::nullopt;
    return ChatPacket{std::move(*sender), std::move(*text)};
}
