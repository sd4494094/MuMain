#include "OztFile.h"

namespace Render::Textures::Ozt
{
namespace
{
constexpr std::size_t WidthOffset = 12;
constexpr std::size_t HeightOffset = 14;
constexpr std::size_t DepthOffset = 16;
constexpr std::size_t DescriptorOffset = 17;
constexpr std::size_t ColorMapOriginOffset = 3;
constexpr std::size_t ColorMapLengthOffset = 5;
constexpr std::size_t ColorMapDepthOffset = 7;
constexpr std::uint8_t UncompressedTrueColor = 2;
constexpr std::uint8_t AlphaBits = 8;

constexpr int ColorBitsPerPixel = 24;
constexpr int AlphaBitsPerPixel = 32;
constexpr int BitsPerByte = 8;
constexpr std::uint8_t OpaqueAlpha = 255;

// TGA numbers are little endian.
int ReadUInt16(std::span<const std::uint8_t> file, std::size_t offset)
{
    return file[offset] | (file[offset + 1] << 8);
}

bool HasSupportedTgaLayout(std::span<const std::uint8_t> tga)
{
    if (tga[0] != 0 || tga[1] != 0 || tga[2] != UncompressedTrueColor || ReadUInt16(tga, ColorMapOriginOffset) != 0 ||
        ReadUInt16(tga, ColorMapLengthOffset) != 0)
    {
        return false;
    }

    const bool rgb = tga[DepthOffset] == ColorBitsPerPixel && tga[DescriptorOffset] == 0;
    const bool rgba =
        tga[DepthOffset] == AlphaBitsPerPixel && (tga[DescriptorOffset] == 0 || tga[DescriptorOffset] == AlphaBits);
    return rgb || rgba;
}

bool IsReadableFormat(const Header& header, int maxWidth, int maxHeight)
{
    const bool readableDepth = header.bitsPerPixel == ColorBitsPerPixel || header.bitsPerPixel == AlphaBitsPerPixel;
    return readableDepth && header.width > 0 && header.height > 0 && header.width <= maxWidth &&
           header.height <= maxHeight;
}

void CopyRow(const std::uint8_t* source, std::uint8_t* target, int width, std::size_t sourcePixelBytes)
{
    for (int x = 0; x < width; ++x)
    {
        // The file stores BGR or BGRA; a BGR image has no transparency.
        target[0] = source[2];
        target[1] = source[1];
        target[2] = source[0];
        target[3] = sourcePixelBytes == BytesPerPixel ? source[3] : OpaqueAlpha;
        source += sourcePixelBytes;
        target += BytesPerPixel;
    }
}
} // namespace

bool IsUncompressedTga(std::span<const std::uint8_t> file, std::size_t headerOffset)
{
    if (headerOffset > file.size() || file.size() - headerOffset < TgaHeaderSize)
    {
        return false;
    }
    const auto tga = file.subspan(headerOffset, TgaHeaderSize);
    // Require a zero color-map depth as part of identifying a TGA payload in an OZJ.
    return HasSupportedTgaLayout(tga) && tga[ColorMapDepthOffset] == 0 && ReadUInt16(tga, WidthOffset) > 0 &&
           ReadUInt16(tga, HeightOffset) > 0;
}

Header ReadHeader(std::span<const std::uint8_t> file, int maxWidth, int maxHeight, std::size_t headerOffset)
{
    Header header;
    if (headerOffset > file.size() || file.size() - headerOffset < TgaHeaderSize)
    {
        header.status = Status::TooSmall;
        return header;
    }

    header.pixelOffset = headerOffset + TgaHeaderSize;
    header.width = ReadUInt16(file, headerOffset + WidthOffset);
    header.height = ReadUInt16(file, headerOffset + HeightOffset);
    header.bitsPerPixel = file[headerOffset + DepthOffset];
    // Shipped OZT files can give a depth for the absent color map. Its depth
    // consumes no bytes and is ignored when reading a known TGA payload.
    if (!IsReadableFormat(header, maxWidth, maxHeight) ||
        !HasSupportedTgaLayout(file.subspan(headerOffset, TgaHeaderSize)))
    {
        header.status = Status::InvalidFormat;
        return header;
    }

    // This layout stores its pixels directly after the header.
    const auto sourcePixelBytes = static_cast<std::size_t>(header.bitsPerPixel / BitsPerByte);
    const std::size_t pixelBytes =
        static_cast<std::size_t>(header.width) * static_cast<std::size_t>(header.height) * sourcePixelBytes;
    if (file.size() - header.pixelOffset < pixelBytes)
    {
        header.status = Status::TooSmall;
        return header;
    }

    header.status = Status::Valid;
    return header;
}

void CopyPixels(std::span<const std::uint8_t> file, const Header& header, std::span<std::uint8_t> texture,
                int textureWidth)
{
    if (header.status != Status::Valid || textureWidth < header.width ||
        !IsReadableFormat(header, textureWidth, header.height) || header.pixelOffset > file.size())
    {
        return;
    }

    const std::size_t textureRowBytes = static_cast<std::size_t>(textureWidth) * BytesPerPixel;
    const auto sourcePixelBytes = static_cast<std::size_t>(header.bitsPerPixel / BitsPerByte);
    const std::size_t sourceRowBytes = static_cast<std::size_t>(header.width) * sourcePixelBytes;
    if (static_cast<std::size_t>(header.height) > (file.size() - header.pixelOffset) / sourceRowBytes ||
        static_cast<std::size_t>(header.height) > texture.size() / textureRowBytes)
    {
        return;
    }
    const std::uint8_t* source = file.data() + header.pixelOffset;
    for (int y = 0; y < header.height; ++y)
    {
        // The file's rows go from the bottom up, the texture's from the top down.
        const auto textureRow = static_cast<std::size_t>(header.height - 1 - y);
        std::uint8_t* target = texture.data() + textureRow * textureRowBytes;
        CopyRow(source, target, header.width, sourcePixelBytes);
        source += sourceRowBytes;
    }
}
} // namespace Render::Textures::Ozt
