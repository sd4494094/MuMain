#pragma once

#include "Core/Globals/_define.h"
#include "Network/Server/ItemIdentity.h"

#include <cstdint>
#include <limits>

extern std::uint8_t Version[5];

namespace Network::Items
{
inline constexpr int FirstAdditionalSlot = EQUIPMENT_MOUNT;
inline constexpr int AdditionalSlotCount = MAX_EQUIPMENT - FirstAdditionalSlot;
inline constexpr int InventoryAddressEnd = MAX_MY_INVENTORY_EX_INDEX + MAX_PERSONALSHOP_INVEN;
inline constexpr int MissingSlot = std::numeric_limits<std::uint8_t>::max();

// The UI uses the 16-slot layout even when connected to a server with 12 equipment slots.
constexpr int ToLocalSlot(int slot, bool additionalEquipment)
{
    if (slot < 0 || slot >= (additionalEquipment ? InventoryAddressEnd : InventoryAddressEnd - AdditionalSlotCount))
        return MissingSlot;
    if (additionalEquipment || slot < FirstAdditionalSlot)
        return slot;
    return slot + AdditionalSlotCount;
}

constexpr std::uint8_t ToWireSlot(int slot, bool additionalEquipment)
{
    if (slot < 0 || slot >= InventoryAddressEnd)
        return MissingSlot;
    if (additionalEquipment || slot < FirstAdditionalSlot)
        return static_cast<std::uint8_t>(slot);
    if (slot < MAX_EQUIPMENT)
        return MissingSlot;
    return static_cast<std::uint8_t>(slot - AdditionalSlotCount);
}
inline bool HasAdditionalEquipment()
{
    return UsesAdditionalEquipment(Version);
}

inline int ToLocalSlot(int slot)
{
    return ToLocalSlot(slot, HasAdditionalEquipment());
}

inline std::uint8_t ToWireSlot(int slot)
{
    return ToWireSlot(slot, HasAdditionalEquipment());
}
} // namespace Network::Items
