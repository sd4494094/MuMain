#include "ItemGridGeometry.h"

#include <algorithm>
#include <cmath>
#include <limits>

namespace
{
// Layout readback and a pointer sampled in adjacent frames can differ by a few float ULPs.
// Snap only that numerical uncertainty; a deliberate offset still selects the adjacent cell.
int AnchoredCoordinate(float pointer, float origin, float pitch, float anchor)
{
    constexpr double LayoutRoundoffUlps = 4.0;
    const double coordinate = (static_cast<double>(pointer) - origin) / pitch - anchor;
    const double nearest = std::round(coordinate);
    const double magnitude = std::max({std::abs(pointer), std::abs(origin), pitch});
    const double tolerance = LayoutRoundoffUlps * std::numeric_limits<float>::epsilon() * magnitude / pitch;
    return static_cast<int>(std::floor(std::abs(coordinate - nearest) <= tolerance ? nearest : coordinate));
}
} // namespace

namespace UI::Items
{
GridGeometry::GridGeometry(float left, float top, float pitchX, float pitchY, int columns, int rows)
    : m_Left(left), m_Top(top), m_PitchX(pitchX > 0.f ? pitchX : DefaultPitch),
      m_PitchY(pitchY > 0.f ? pitchY : DefaultPitch), m_Columns(columns), m_Rows(rows)
{
}

bool GridGeometry::Contains(float x, float y) const
{
    const GridRect box = Bounds();
    return x >= box.x && x < box.x + box.width && y >= box.y && y < box.y + box.height;
}

bool GridGeometry::CellAt(float x, float y, int& column, int& row) const
{
    if (!Contains(x, y))
        return false;
    column = static_cast<int>((x - m_Left) / m_PitchX);
    row = static_cast<int>((y - m_Top) / m_PitchY);
    if (column >= m_Columns)
        column = m_Columns - 1;
    if (row >= m_Rows)
        row = m_Rows - 1;
    return true;
}

void GridGeometry::CellOf(float x, float y, int& column, int& row) const
{
    if (CellAt(x, y, column, row))
        return;
    const float dx = x - m_Left;
    const float dy = y - m_Top;
    column = static_cast<int>(dx / m_PitchX) - (dx < 0.f ? 1 : 0);
    row = static_cast<int>(dy / m_PitchY) - (dy < 0.f ? 1 : 0);
}

GridRect GridGeometry::CellsRect(int column, int row, int width, int height) const
{
    return {m_Left + column * m_PitchX, m_Top + row * m_PitchY, width * m_PitchX, height * m_PitchY};
}

void AnchoredTopLeft(float pointerX, float pointerY, const PickupAnchor& anchor, float pitchX, float pitchY, int& left,
                     int& top)
{
    left = static_cast<int>(std::lround(pointerX - anchor.column * pitchX));
    top = static_cast<int>(std::lround(pointerY - anchor.row * pitchY));
}

bool AnchoredCell(const GridGeometry& grid, float pointerX, float pointerY, const PickupAnchor& anchor, int& column,
                  int& row)
{
    column = AnchoredCoordinate(pointerX, grid.Left(), grid.PitchX(), anchor.column);
    row = AnchoredCoordinate(pointerY, grid.Top(), grid.PitchY(), anchor.row);
    return column >= 0 && column < grid.Columns() && row >= 0 && row < grid.Rows();
}
} // namespace UI::Items
