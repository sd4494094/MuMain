#include "stdafx.h"

#include "Render/Characters/MuExRider.h"

#include "Core/Utilities/Log/MuLogger.h"
#include "Data/DataHandler/LoadData.h"
#include "Data/GameData/ItemData/ItemType.h"
#include "Engine/Object/PlayerActionState.h"
#include "Engine/Object/ZzzCharacter.h"
#include "Engine/Object/ZzzObject.h"
#include "Render/Models/ZzzBMD.h"
#include "Render/Terrain/ZzzLodTerrain.h"
#include "Scenes/MainScene.h"
#include "World/MapInfra/MapManager.h"

namespace Render::Characters::MuExRider
{
namespace
{
enum Motion
{
    Stand,
    Walk,
    Run,
    Skill,
    Bend
};
struct RiderModel
{
    const wchar_t* file;
    float scale;
    std::array<unsigned short, 5> actions;
    bool castsShadow = true; // RiderData enables shadows for these ten models.
};

// RiderData applies these records to item numbers 200 through 209 in group 17.
constexpr int RiderGroup = 17;
constexpr int FirstRiderItem = 200;
constexpr std::array Riders{
    RiderModel{L"Rider_Wolf", 0.9f, {0, 1, 2, 3, 5}},
    RiderModel{L"Rider_GhostFenril", 0.9f, {0, 1, 2, 3, 5}},
    RiderModel{L"Rider_Icedragon", 0.9f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Icedragon_Up", 0.9f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Fiercelion", 1.f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Fiercelion_Up", 1.f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Shiningtails", 1.1f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Shiningtails_Up", 1.1f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Ur", 0.17f, {0, 2, 3, 4, 4}},
    RiderModel{L"Rider_Ur_Up", 0.17f, {0, 2, 3, 4, 4}},
};
static_assert(Riders.size() == MODEL_MUEX_RIDER_END - MODEL_MUEX_RIDER);

Motion PlayerMotion(unsigned short action)
{
    if (action >= PLAYER_WALK_MALE && action <= PLAYER_WALK_SWIM)
        return Walk;
    if ((action >= PLAYER_RUN && action <= PLAYER_RUN_RIDE_WEAPON) || action == PLAYER_RUN_RIDE_HORSE)
        return Run;
    if (Engine::Object::IsSitOrPoseAction(action))
        return Bend;
    if (Engine::Object::IsAttackAction(action) || action == PLAYER_ATTACK_RIDE_ATTACK_MAGIC)
        return Skill;
    return Stand;
}

float FrameForPlayerAction(const OBJECT& player, const BMD& rider, unsigned short action)
{
    const BMD& playerModel = Models[MODEL_PLAYER];
    if (player.CurrentAction >= playerModel.NumActions)
        return 0.f;
    const int playerKeys = playerModel.Actions[player.CurrentAction].NumAnimationKeys;
    const int riderKeys = rider.Actions[action].NumAnimationKeys;
    if (playerKeys <= 1 || riderKeys <= 1)
        return 0.f;
    const float phase = std::clamp(player.AnimationFrame / (playerKeys - 1.f), 0.f, 1.f);
    return phase * (riderKeys - 1.f);
}

int RiderIndex(const CHARACTER& character)
{
    const int item = &character == Hero && CharacterMachine != nullptr
                         ? CharacterMachine->Equipment[EQUIPMENT_MOUNT].Type
                         : character.AdditionalEquipment.front();
    if (item < 0 || Data::Items::GetItemGroup(item) != RiderGroup)
        return -1;
    const int index = Data::Items::GetItemNumber(item) - FirstRiderItem;
    return index >= 0 && index < static_cast<int>(Riders.size()) ? index : -1;
}

void DrawShadow(BMD& model)
{
    constexpr float shadowAlpha = 0.2f; // Match MuMain's other ground mounts.
    const float height = model.BodyOrigin[2];
    model.BodyOrigin[2] = RequestTerrainHeight(model.BodyOrigin[0], model.BodyOrigin[1]);
    model.RenderBodyShadow(-1, -1, -1, -1, nullptr, 0, shadowAlpha);
    model.BodyOrigin[2] = height;
}
} // namespace

void LoadModels()
{
    constexpr auto ModelDirectory = L"Data\\Rider\\";
    const std::array folders{std::wstring(L"Rider\\")};
    for (int index = 0; index < static_cast<int>(Riders.size()); ++index)
    {
        const int slot = MODEL_MUEX_RIDER + index;
        if (!gLoadData.AccessModel(slot, ModelDirectory, Riders[index].file, -1, true))
            continue;
        std::vector<TextureProblem> problems;
        gLoadData.OpenTexture(slot, folders, problems);
        for (const auto& problem : problems)
        {
            MU_LOG_WARN(mu::log::Get("data"), "MuEx rider {} texture {} could not be loaded from Data/Rider", index,
                        mu_wchar_to_utf8(problem.fileName.c_str()));
        }
    }
}

void Draw(const CHARACTER& character, const OBJECT& player)
{
    if (SceneFlag != MAIN_SCENE || player.Kind != KIND_PLAYER || character.Dead > 0 || player.Alpha < 0.01f ||
        gMapManager.InChaosCastle())
        return;
    const int index = RiderIndex(character);
    if (index < 0)
        return;

    const auto& definition = Riders[index];
    const int slot = MODEL_MUEX_RIDER + index;
    BMD& model = Models[slot];
    const auto action = definition.actions[PlayerMotion(player.CurrentAction)];
    if (model.NumMeshs == 0 || action >= model.NumActions)
        return;

    OBJECT rider;
    rider.Type = slot;
    rider.Owner = const_cast<OBJECT*>(&player);
    rider.Scale = definition.scale;
    rider.Alpha = player.Alpha;
    rider.LightEnable = player.LightEnable;
    rider.HiddenMesh = -1;
    rider.BlendMesh = -1;
    rider.BlendMeshLight = 1.f;
    rider.CurrentAction = rider.PriorAction = action;
    rider.AnimationFrame = rider.PriorAnimationFrame = FrameForPlayerAction(player, model, action);
    VectorCopy(player.Position, rider.Position);
    VectorCopy(player.Angle, rider.Angle);
    VectorCopy(player.Light, rider.Light);
    const bool cloaked = player.m_BuffMap.isBuff(eBuff_Cloaking);
    const int extra = cloaked ? 10 : 0;
    if (!Calc_RenderObject(&rider, false, 0, extra))
        return;
    Draw_RenderObject(&rider, false, 0, extra);

    if (definition.castsShadow && !character.HideShadow && !cloaked && player.Alpha >= 0.5f &&
        gMapManager.WorldActive != WD_10HEAVEN && !gMapManager.InHellas())
        DrawShadow(model);
}
} // namespace Render::Characters::MuExRider
