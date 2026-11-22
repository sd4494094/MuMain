#include <doctest.h>

#include "GameLogic/Items/PotionStacking.h"

using GameLogic::Items::CanStackNormalPotions;

TEST_CASE("normal potion stacks merge old packs and bulk packs up to the target capacity")
{
    for (int number : {0, 1, 2, 3, 4, 5, 6, 8})
    {
        CHECK(CanStackNormalPotions(number, 0, 3, number, 0, 97));
        CHECK(CanStackNormalPotions(number, 0, 100, number, 0, 1));
        CHECK(CanStackNormalPotions(number, 1, 3, number, 1, 99));
        CHECK_FALSE(CanStackNormalPotions(number, 0, 1, number, 0, 100));
        CHECK_FALSE(CanStackNormalPotions(number, 0, 101, number, 0, 1));
        CHECK_FALSE(CanStackNormalPotions(number, 0, 3, number, 1, 1));
        CHECK_FALSE(CanStackNormalPotions(number, 0, 0, number, 0, 1));
    }
}

TEST_CASE("normal potion capacity cannot enable unrelated items or mix item types")
{
    CHECK_FALSE(CanStackNormalPotions(3, 0, 3, 6, 0, 1));
    for (int number : {-1, 7, 9, 10, 35, 38, 70, 71})
        CHECK_FALSE(CanStackNormalPotions(number, 0, 3, number, 0, 1));
}
