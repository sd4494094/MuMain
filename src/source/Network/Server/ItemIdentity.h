#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <span>

namespace Network::Items
{
inline constexpr std::array<std::uint8_t, 5> LegacyVersion{'2', '0', '4', '0', '4'};
inline constexpr std::array<std::uint8_t, 5> ExpandedVersion{'2', '0', '4', '0', '5'};
inline constexpr std::array<std::uint8_t, 5> EquipmentVersion{'2', '0', '4', '0', '6'};

inline constexpr bool UsesAdditionalEquipment(std::span<const std::uint8_t> version)
{
    return std::ranges::equal(version, EquipmentVersion);
}

inline constexpr const std::array<std::uint8_t, 5>& SelectVersion(std::span<const std::uint8_t> version)
{
    if (UsesAdditionalEquipment(version))
        return EquipmentVersion;
    if (std::ranges::equal(version, ExpandedVersion))
        return ExpandedVersion;
    return LegacyVersion;
}

struct ItemIdentity
{
    int group;
    int number;
};

inline bool UsesExpandedGroups(std::span<const std::uint8_t> version)
{
    return std::ranges::equal(version, ExpandedVersion) || UsesAdditionalEquipment(version);
}

constexpr ItemIdentity ReadIdentity(std::uint8_t high, std::uint8_t low, bool expanded)
{
    if (!expanded)
    {
        return {high >> 4, ((high & 0x0F) << 8) | low};
    }
    // The high group bit leaves the two Fenrir variant bits in their existing positions.
    return {(high >> 4) | ((high & 0x08) << 1), ((high & 1) << 8) | low};
}

constexpr bool HasEquipment(std::uint8_t high, std::uint8_t low, bool expanded)
{
    if (expanded)
    {
        return high != 0xFF || low != 0xFF;
    }
    return high != 0xFF && low != 0xFF;
}
} // namespace Network::Items
