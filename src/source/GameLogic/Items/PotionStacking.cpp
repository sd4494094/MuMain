#include "PotionStacking.h"

namespace
{
constexpr int LastNormalPotionNumber = 6;
constexpr int AntidoteNumber = 8;

bool IsNormalPotion(int number)
{
    return (number >= 0 && number <= LastNormalPotionNumber) || number == AntidoteNumber;
}
} // namespace

bool GameLogic::Items::CanStackNormalPotions(int sourceNumber, int sourceLevel, int sourceCount, int targetNumber,
                                             int targetLevel, int targetCount)
{
    return IsNormalPotion(sourceNumber) && sourceNumber == targetNumber && sourceLevel == targetLevel &&
           sourceCount > 0 && sourceCount <= NormalPotionMaximumStack && targetCount > 0 &&
           targetCount < NormalPotionMaximumStack;
}
