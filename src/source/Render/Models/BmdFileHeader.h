#pragma once

#include <cstdint>
#include <span>

namespace Render::Models
{
bool HasBmdHeader(std::span<const std::uint8_t> bytes);

// A zero-version header followed by a zeroed name and zero mesh/bone/action counts.
// This recognizes only the exact empty carrier, not other version-zero models.
bool IsEmptyBmdPlaceholder(std::span<const std::uint8_t> bytes);
} // namespace Render::Models
