#include "doctest.h"

#include "Network/Server/ChatPacket.h"

#include <string_view>
#include <vector>

namespace
{
std::vector<std::uint8_t> ChatFrame(std::uint8_t type, std::string_view name, std::string_view message)
{
    constexpr std::size_t SenderSize = 10;
    std::vector<std::uint8_t> frame{0xc1, 0, type};
    frame.insert(frame.end(), name.begin(), name.end());
    frame.resize(3 + SenderSize);
    frame.insert(frame.end(), message.begin(), message.end());
    frame.push_back(0);
    frame[1] = static_cast<std::uint8_t>(frame.size());
    return frame;
}
} // namespace

TEST_CASE("ChatPacket decodes normal and whisper UTF-8 text [network][chat]")
{
    const std::string_view chinese = "\xE4\xB8\xAD\xE6\x96\x87";
    for (const std::uint8_t type : {0x00, 0x02})
    {
        const auto parsed = Network::ChatPacket::Parse(ChatFrame(type, "TenLetters", chinese));
        REQUIRE(parsed);
        CHECK(parsed->sender == L"TenLetters");
        CHECK(parsed->text == L"\u4E2D\u6587");
    }
}

TEST_CASE("ChatPacket keeps channel markers and preserves complete characters [network][chat]")
{
    const std::string text = "@@" + std::string(87, 'a') + "\xF0\x9F\x98\x80";
    const auto parsed = Network::ChatPacket::Parse(ChatFrame(0x00, "test2Dk", text));
    REQUIRE(parsed);
    CHECK(parsed->sender == L"test2Dk");
    CHECK(parsed->text == L"@@" + std::wstring(87, L'a'));
}
