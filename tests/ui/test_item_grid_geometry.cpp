#include "doctest.h"
#include "UI/Inventory/ItemGridGeometry.h"

using UI::Items::AnchoredCell;
using UI::Items::AnchoredTopLeft;
using UI::Items::GridGeometry;
using UI::Items::PickupAnchor;

TEST_CASE("an item grid finds the cell under a point at the original pitch")
{
    const GridGeometry grid{100.f, 200.f, 20.f, 20.f, 8, 4};
    int column = -1;
    int row = -1;

    REQUIRE(grid.CellAt(100.f, 200.f, column, row));
    CHECK(column == 0);
    CHECK(row == 0);
    REQUIRE(grid.CellAt(119.f, 219.f, column, row));
    CHECK(column == 0);
    CHECK(row == 0);
    REQUIRE(grid.CellAt(120.f, 220.f, column, row));
    CHECK(column == 1);
    CHECK(row == 1);
    REQUIRE(grid.CellAt(259.f, 279.f, column, row));
    CHECK(column == 7);
    CHECK(row == 3);

    CHECK_FALSE(grid.CellAt(260.f, 210.f, column, row));
    CHECK_FALSE(grid.CellAt(99.f, 210.f, column, row));
    CHECK_FALSE(grid.CellAt(110.f, 280.f, column, row));
}

TEST_CASE("an item grid counts cells off its edges as the original did")
{
    const GridGeometry grid{100.f, 200.f, 20.f, 20.f, 8, 4};
    // For every offset the original's (d / 20) - (d < 0 ? 1 : 0), in integer arithmetic.
    for (int d = -45; d <= 200; ++d)
    {
        int column = 0;
        int row = 0;
        grid.CellOf(100.f + d, 200.f + d, column, row);
        const int expected = d / 20 - (d < 0 ? 1 : 0);
        CHECK(column == (d >= 0 && d < 160 ? d / 20 : expected));
        CHECK(row == (d >= 0 && d < 80 ? d / 20 : expected));
    }
}

TEST_CASE("an item grid follows the theme's pitch")
{
    const GridGeometry grid{10.f, 10.f, 24.f, 26.f, 8, 8};
    int column = -1;
    int row = -1;
    REQUIRE(grid.CellAt(10.f + 24.f * 3 + 23.f, 10.f + 26.f * 5, column, row));
    CHECK(column == 3);
    CHECK(row == 5);

    const auto box = grid.CellsRect(2, 1, 2, 3);
    CHECK(box.x == doctest::Approx(58.f));
    CHECK(box.y == doctest::Approx(36.f));
    CHECK(box.width == doctest::Approx(48.f));
    CHECK(box.height == doctest::Approx(78.f));

    const auto bounds = grid.Bounds();
    CHECK(bounds.width == doctest::Approx(192.f));
    CHECK(bounds.height == doctest::Approx(208.f));
}

TEST_CASE("an item grid without a laid-out pitch keeps the original's")
{
    const GridGeometry grid{0.f, 0.f, 0.f, -1.f, 8, 8};
    CHECK(grid.PitchX() == GridGeometry::DefaultPitch);
    CHECK(grid.PitchY() == GridGeometry::DefaultPitch);
}

TEST_CASE("a dragged item keeps its hold across grid pitches")
{
    // Held 37 x 13 px into a 2 x 2 item on a 20 pitch.
    const PickupAnchor anchor{37.f / 20.f, 13.f / 20.f};
    int left = 0;
    int top = 0;

    AnchoredTopLeft(500.f, 300.f, anchor, 20.f, 20.f, left, top);
    CHECK(left == 463);
    CHECK(top == 287);

    // The same point of the item on a 40 pitch: 74 x 26 in.
    AnchoredTopLeft(500.f, 300.f, anchor, 40.f, 40.f, left, top);
    CHECK(left == 426);
    CHECK(top == 274);

    // Every whole-pixel hold on a 20 pitch round-trips exactly.
    for (int offset = 0; offset < 80; ++offset)
    {
        const PickupAnchor hold{offset / 20.f, offset / 20.f};
        AnchoredTopLeft(1000.f, 1000.f, hold, 20.f, 20.f, left, top);
        CHECK(left == 1000 - offset);
        CHECK(top == 1000 - offset);
    }
}

TEST_CASE("an equipment drop follows fractional drawn cell boundaries")
{
    const GridGeometry grid{744.000061f, 315.200012f, 32.f, 32.f, 8, 8};
    const PickupAnchor centre{0.5f, 1.5f}; // a one-by-three weapon
    int column = -1;
    int row = -1;
    REQUIRE(AnchoredCell(grid, 856.000061f, 491.200027f, centre, column, row));
    CHECK(column == 3);
    CHECK(row == 4);
}

TEST_CASE("anchored drops retain their cells across fractional origins and scales")
{
    const PickupAnchor centre{1.f, 1.5f}; // a two-by-three item
    for (const float scale : {0.75f, 1.f, 1.25f, 1.5f})
    {
        for (const float fraction : {0.25f, 0.5f, 0.75f})
        {
            const GridGeometry grid{100.f + fraction, 200.f + fraction, 20.f * scale, 20.f * scale, 8, 8};
            const auto area = grid.CellsRect(3, 4, 2, 3);
            int column = -1;
            int row = -1;
            REQUIRE(AnchoredCell(grid, area.x + area.width / 2.f, area.y + area.height / 2.f, centre, column, row));
            CHECK(column == 3);
            CHECK(row == 4);
            CHECK_FALSE(AnchoredCell(grid, grid.Left() - 1.f, grid.Top(), centre, column, row));
        }
    }
}

TEST_CASE("an equipment drop tolerates adjacent-frame layout roundoff")
{
    // Captured at AnchoredCell entry in a real GUI session; the geometry changed after slot-pixel.
    const GridGeometry grid{744.000061f, 315.200073f, 31.9999924f, 31.9999924f, 8, 8};
    const PickupAnchor centre{0.500000119f, 1.50000036f};
    int column = -1;
    int row = -1;
    REQUIRE(AnchoredCell(grid, 856.000061f, 491.200012f, centre, column, row));
    CHECK(column == 3);
    CHECK(row == 4);

    // Real pointer movement across the boundary must not be rounded into the next cell.
    REQUIRE(AnchoredCell(grid, 856.000061f - 0.01f, 491.200012f - 0.01f, centre, column, row));
    CHECK(column == 2);
    CHECK(row == 3);
    REQUIRE(AnchoredCell(grid, 856.000061f + 0.01f, 491.200012f + 0.01f, centre, column, row));
    CHECK(column == 3);
    CHECK(row == 4);

    const auto bounds = grid.Bounds();
    CHECK_FALSE(
        AnchoredCell(grid, bounds.x + bounds.width + centre.column * grid.PitchX(), 491.200012f, centre, column, row));
}
