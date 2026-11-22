#pragma once

namespace GameLogic::Items
{
// Matches the capacity configured for normal consumables on the server.
constexpr int NormalPotionMaximumStack = 100;

// Item numbers are relative to the potion group. Full source stacks can be partially merged.
bool CanStackNormalPotions(int sourceNumber, int sourceLevel, int sourceCount, int targetNumber, int targetLevel,
                           int targetCount);
} // namespace GameLogic::Items
