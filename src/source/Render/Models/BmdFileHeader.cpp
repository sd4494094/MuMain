#include "BmdFileHeader.h"

#include <algorithm>

namespace Render::Models
{
namespace
{
constexpr std::size_t BmdHeaderBytes = 4;
constexpr std::size_t BmdNameBytes = 32;
constexpr std::size_t BmdCountBytes = 3 * sizeof(std::int16_t);
constexpr std::size_t EmptyBmdBytes = BmdHeaderBytes + BmdNameBytes + BmdCountBytes;
} // namespace

bool HasBmdHeader(std::span<const std::uint8_t> bytes)
{
    return bytes.size() >= BmdHeaderBytes && bytes[0] == 'B' && bytes[1] == 'M' && bytes[2] == 'D';
}

bool IsEmptyBmdPlaceholder(std::span<const std::uint8_t> bytes)
{
    return bytes.size() == EmptyBmdBytes && HasBmdHeader(bytes) &&
           std::all_of(bytes.begin() + (BmdHeaderBytes - 1), bytes.end(), [](std::uint8_t byte) { return byte == 0; });
}
} // namespace Render::Models
