#include <algorithm>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <limits>
#include <string>
#include <vector>

#include <doctest.h>

#include "Render/Textures/OztFile.h"

namespace
{
namespace Ozt = Render::Textures::Ozt;

// The largest texture of CGlobalBitmap (MAX_WIDTH, MAX_HEIGHT).
constexpr int MaxSize = 1024;

// The TGA header starts after the 4 bytes in front.
constexpr std::size_t ImageTypeOffset = 4 + 2;
constexpr std::size_t WidthOffset = 4 + 12;
constexpr std::size_t HeightOffset = 4 + 14;
constexpr std::size_t DepthOffset = 4 + 16;
constexpr std::uint8_t UncompressedTrueColor = 2;

const std::filesystem::path DataDirectory = MU_TEST_DATA_DIR;

void WriteUInt16(std::vector<std::uint8_t>& file, std::size_t offset, int value)
{
    file[offset] = static_cast<std::uint8_t>(value & 0xFF);
    file[offset + 1] = static_cast<std::uint8_t>(value >> 8);
}

// A whole OZT file that ends with its last pixel. Pixel i is stored as the
// sequential BGR or BGRA bytes (bottom row first), cut to 8 bits.
std::vector<std::uint8_t> MakeOzt(int width, int height, int bitsPerPixel = 32)
{
    const std::size_t pixelBytes =
        static_cast<std::size_t>(width) * static_cast<std::size_t>(height) * static_cast<std::size_t>(bitsPerPixel / 8);
    std::vector<std::uint8_t> file(Ozt::HeaderSize + pixelBytes, 0);
    file[ImageTypeOffset] = UncompressedTrueColor;
    WriteUInt16(file, WidthOffset, width);
    WriteUInt16(file, HeightOffset, height);
    file[DepthOffset] = static_cast<std::uint8_t>(bitsPerPixel);
    for (std::size_t i = 0; i < pixelBytes; ++i)
    {
        file[Ozt::HeaderSize + i] = static_cast<std::uint8_t>(i);
    }
    return file;
}

Ozt::Status ReadStatus(const std::vector<std::uint8_t>& file)
{
    return Ozt::ReadHeader(file, MaxSize, MaxSize).status;
}

bool IsOztFile(const std::filesystem::path& path)
{
    std::string extension = path.extension().string();
    std::transform(extension.begin(), extension.end(), extension.begin(),
                   [](unsigned char character) { return static_cast<char>(std::tolower(character)); });
    return extension == ".ozt";
}

std::vector<std::uint8_t> ReadFile(const std::filesystem::path& path)
{
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(std::filesystem::file_size(path)));
    std::ifstream file(path, std::ios::binary);
    file.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
    return bytes;
}
} // namespace

TEST_CASE("an OZT file that ends with its last pixel is valid [render][ozt_file]")
{
    const Ozt::Header header = Ozt::ReadHeader(MakeOzt(256, 256), MaxSize, MaxSize);

    CHECK(header.status == Ozt::Status::Valid);
    CHECK(header.width == 256);
    CHECK(header.height == 256);
    CHECK(header.bitsPerPixel == 32);
}

TEST_CASE("bytes after the pixels keep an OZT file valid [render][ozt_file]")
{
    // Most shipped files end with the 26 bytes of a TGA footer.
    std::vector<std::uint8_t> file = MakeOzt(2, 2);
    file.resize(file.size() + 26);

    CHECK(ReadStatus(file) == Ozt::Status::Valid);
}

TEST_CASE("an OZT file cut off in the header is too small [render][ozt_file]")
{
    const std::vector<std::uint8_t> whole = MakeOzt(2, 2);
    for (const std::size_t size : {std::size_t{0}, std::size_t{4}, std::size_t{18}, Ozt::HeaderSize - 1})
    {
        CAPTURE(size);
        const std::vector<std::uint8_t> file(whole.begin(), whole.begin() + static_cast<std::ptrdiff_t>(size));
        CHECK(ReadStatus(file) == Ozt::Status::TooSmall);
    }
}

TEST_CASE("an OZT file cut off in the pixels is too small [render][ozt_file]")
{
    // The header says 256 x 256 at 32 bit: 256 KiB of pixels.
    std::vector<std::uint8_t> file = MakeOzt(256, 256);
    file.pop_back();
    CHECK(ReadStatus(file) == Ozt::Status::TooSmall);

    file.resize(Ozt::HeaderSize);
    CHECK(ReadStatus(file) == Ozt::Status::TooSmall);
}

TEST_CASE("OZT files the game cannot read have an invalid format [render][ozt_file]")
{
    const Ozt::Header depth16 = Ozt::ReadHeader(MakeOzt(2, 3, 16), MaxSize, MaxSize);
    CHECK(depth16.status == Ozt::Status::InvalidFormat);
    CHECK(depth16.bitsPerPixel == 16);
    CHECK(depth16.width == 2);
    CHECK(depth16.height == 3);

    CHECK(ReadStatus(MakeOzt(0, 2)) == Ozt::Status::InvalidFormat);
    CHECK(ReadStatus(MakeOzt(2, 0)) == Ozt::Status::InvalidFormat);
    CHECK(ReadStatus(MakeOzt(MaxSize + 1, 1)) == Ozt::Status::InvalidFormat);
    CHECK(ReadStatus(MakeOzt(1, MaxSize + 1)) == Ozt::Status::InvalidFormat);
}

TEST_CASE("the format of an OZT file is checked before its pixels [render][ozt_file]")
{
    // The log names an unsupported depth even when the pixels are cut off.
    std::vector<std::uint8_t> file = MakeOzt(2, 2, 16);
    file.resize(Ozt::HeaderSize);

    CHECK(ReadStatus(file) == Ozt::Status::InvalidFormat);
}

TEST_CASE("OZT rejects layouts that would change the pixel interpretation [render][ozt_file]")
{
    constexpr auto tgaStart = Ozt::DefaultHeaderOffset;
    const auto whole = MakeOzt(2, 2);
    for (const auto offset : {0u, 1u, 3u, 4u, 5u, 6u})
    {
        auto file = whole;
        file[tgaStart + offset] = 1;
        CAPTURE(offset);
        CHECK(ReadStatus(file) == Ozt::Status::InvalidFormat);
    }

    auto rle = whole;
    rle[ImageTypeOffset] = 10;
    CHECK(ReadStatus(rle) == Ozt::Status::InvalidFormat);

    constexpr auto descriptorOffset = tgaStart + 17;
    for (const std::uint8_t descriptor : {0x10, 0x20, 0x40, 0x80})
    {
        auto file = whole;
        file[descriptorOffset] = descriptor;
        CAPTURE(descriptor);
        CHECK(ReadStatus(file) == Ozt::Status::InvalidFormat);
    }
}

TEST_CASE("OZT ignores the depth of the absent color map [render][ozt_file]")
{
    for (const auto depth : {24, 32})
    {
        auto file = MakeOzt(2, 2, depth);
        file[Ozt::DefaultHeaderOffset + 7] = 24;
        CHECK(ReadStatus(file) == Ozt::Status::Valid);
    }
}

TEST_CASE("24 bit OZT pixels become opaque RGBA with row padding preserved [render][ozt_file]")
{
    const auto file = MakeOzt(3, 2, 24);
    const auto header = Ozt::ReadHeader(file, MaxSize, MaxSize);
    REQUIRE(header.status == Ozt::Status::Valid);
    CHECK(header.bitsPerPixel == 24);

    constexpr int TextureWidth = 4;
    std::vector<std::uint8_t> texture(TextureWidth * 2 * Ozt::BytesPerPixel, 0);
    Ozt::CopyPixels(file, header, texture, TextureWidth);

    const std::vector<std::uint8_t> expected = {11, 10, 9, 255, 14, 13, 12, 255, 17, 16, 15, 255, 0, 0, 0, 0,
                                                2,  1,  0, 255, 5,  4,  3,  255, 8,  7,  6,  255, 0, 0, 0, 0};
    CHECK(texture == expected);
}

TEST_CASE("24 bit OZT validates the source length before expanding pixels [render][ozt_file]")
{
    auto file = MakeOzt(2, 2, 24);
    CHECK(ReadStatus(file) == Ozt::Status::Valid);
    file.pop_back();
    const auto header = Ozt::ReadHeader(file, MaxSize, MaxSize);
    CHECK(header.status == Ozt::Status::TooSmall);

    std::vector<std::uint8_t> texture(2 * 2 * Ozt::BytesPerPixel, 0);
    Ozt::CopyPixels(file, header, texture, 2);
    CHECK(texture == std::vector<std::uint8_t>(texture.size(), 0));
}

TEST_CASE("the largest OZT texture is valid when it is whole [render][ozt_file]")
{
    std::vector<std::uint8_t> file = MakeOzt(MaxSize, MaxSize);
    CHECK(ReadStatus(file) == Ozt::Status::Valid);

    file.pop_back();
    CHECK(ReadStatus(file) == Ozt::Status::TooSmall);
}

TEST_CASE("OZT pixels are copied top row first as RGBA [render][ozt_file]")
{
    // 3 x 2 pixels into a texture 4 pixels wide, the next power of two.
    const std::vector<std::uint8_t> file = MakeOzt(3, 2);
    const Ozt::Header header = Ozt::ReadHeader(file, MaxSize, MaxSize);
    REQUIRE(header.status == Ozt::Status::Valid);

    constexpr int TextureWidth = 4;
    std::vector<std::uint8_t> texture(static_cast<std::size_t>(TextureWidth) * 2 * Ozt::BytesPerPixel, 0);
    Ozt::CopyPixels(file, header, texture, TextureWidth);

    // The file's second row (pixels 3 to 5) is the texture's top row; the
    // padding pixel stays as it was.
    const std::vector<std::uint8_t> topRow = {14, 13, 12, 15, 18, 17, 16, 19, 22, 21, 20, 23, 0, 0, 0, 0};
    const std::vector<std::uint8_t> bottomRow = {2, 1, 0, 3, 6, 5, 4, 7, 10, 9, 8, 11, 0, 0, 0, 0};
    const auto rowBytes = static_cast<std::ptrdiff_t>(TextureWidth * Ozt::BytesPerPixel);
    CHECK(std::vector<std::uint8_t>(texture.begin(), texture.begin() + rowBytes) == topRow);
    CHECK(std::vector<std::uint8_t>(texture.begin() + rowBytes, texture.end()) == bottomRow);
}

TEST_CASE("nothing is copied from an OZT file that is too small [render][ozt_file]")
{
    std::vector<std::uint8_t> file = MakeOzt(2, 2);
    file.pop_back();
    const Ozt::Header header = Ozt::ReadHeader(file, MaxSize, MaxSize);

    std::vector<std::uint8_t> texture(2 * 2 * Ozt::BytesPerPixel, 0);
    Ozt::CopyPixels(file, header, texture, 2);

    CHECK(texture == std::vector<std::uint8_t>(texture.size(), 0));
}

TEST_CASE("shipped OZT files have a supported layout and complete pixels [render][ozt_file]")
{
    int checked = 0;
    for (const auto& entry : std::filesystem::recursive_directory_iterator(DataDirectory))
    {
        if (!entry.is_regular_file() || !IsOztFile(entry.path()))
        {
            continue;
        }

        const std::string name = entry.path().string();
        CHECK_MESSAGE(ReadStatus(ReadFile(entry.path())) == Ozt::Status::Valid, name);
        ++checked;
    }
    CHECK(checked > 0);
}

TEST_CASE("TGA payload inside OZJ keeps alpha and row order [render][ozt_file]")
{
    auto file = MakeOzt(2, 2);
    file.insert(file.begin(), Ozt::OzjHeaderOffset - Ozt::DefaultHeaderOffset, 0);
    REQUIRE(Ozt::IsUncompressedTga(file, Ozt::OzjHeaderOffset));
    const auto header = Ozt::ReadHeader(file, MaxSize, MaxSize, Ozt::OzjHeaderOffset);
    REQUIRE(header.status == Ozt::Status::Valid);
    CHECK(header.pixelOffset == Ozt::OzjHeaderOffset + Ozt::TgaHeaderSize);
    std::vector<std::uint8_t> texture(16, 0);
    Ozt::CopyPixels(file, header, texture, 2);
    CHECK(texture == std::vector<std::uint8_t>{10, 9, 8, 11, 14, 13, 12, 15, 2, 1, 0, 3, 6, 5, 4, 7});

    file.pop_back();
    CHECK(Ozt::ReadHeader(file, MaxSize, MaxSize, Ozt::OzjHeaderOffset).status == Ozt::Status::TooSmall);
    texture.assign(16, 0);
    Ozt::CopyPixels(file, header, texture, 2);
    CHECK(texture == std::vector<std::uint8_t>(16, 0));
}

TEST_CASE("OZJ TGA detection requires the supported TGA layout [render][ozt_file]")
{
    for (const int depth : {24, 32})
    {
        auto whole = MakeOzt(2, 2, depth);
        whole.insert(whole.begin(), Ozt::OzjHeaderOffset - Ozt::DefaultHeaderOffset, 0);
        REQUIRE(Ozt::IsUncompressedTga(whole, Ozt::OzjHeaderOffset));
        for (const std::size_t relativeOffset : {0u, 1u, 2u, 3u, 4u, 5u, 6u, 7u, 16u, 17u})
        {
            auto invalid = whole;
            invalid[Ozt::OzjHeaderOffset + relativeOffset] = 1;
            CHECK_FALSE(Ozt::IsUncompressedTga(invalid, Ozt::OzjHeaderOffset));
        }
        for (const std::uint8_t descriptor : {0x10, 0x20, 0x40, 0x80})
        {
            auto invalid = whole;
            invalid[Ozt::OzjHeaderOffset + 17] = descriptor;
            CHECK_FALSE(Ozt::IsUncompressedTga(invalid, Ozt::OzjHeaderOffset));
        }
        whole.resize(Ozt::OzjHeaderOffset + Ozt::TgaHeaderSize - 1);
        CHECK_FALSE(Ozt::IsUncompressedTga(whole, Ozt::OzjHeaderOffset));
    }
    CHECK_FALSE(Ozt::IsUncompressedTga({}, std::numeric_limits<std::size_t>::max()));
    CHECK(Ozt::ReadHeader({}, MaxSize, MaxSize, std::numeric_limits<std::size_t>::max()).status ==
          Ozt::Status::TooSmall);
}

TEST_CASE("TGA copy rejects undersized targets [render][ozt_file]")
{
    const auto file = MakeOzt(2, 2);
    const auto header = Ozt::ReadHeader(file, MaxSize, MaxSize);
    std::vector<std::uint8_t> small(15, 0);
    Ozt::CopyPixels(file, header, small, 2);
    CHECK(small == std::vector<std::uint8_t>(15, 0));
    std::vector<std::uint8_t> narrow(16, 0);
    Ozt::CopyPixels(file, header, narrow, 1);
    CHECK(narrow == std::vector<std::uint8_t>(16, 0));
}
