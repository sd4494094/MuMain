#include "stdafx.h"

#include "ServiceNpcAppearance.h"
#include "Data/GameData/MonsterData/ServiceNpcPresentation.h"
#include "Engine/AI/ZzzAI.h"
#include "Engine/Object/ObjectPose.h"
#include "Engine/Object/ZzzCharacter.h"
#include "Engine/Object/ZzzOpenData.h"
#include "Engine/Physics/PhysicsManager.h"
#include "Render/Terrain/ZzzLodTerrain.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <span>
#include <string_view>

namespace
{
constexpr int ShowcaseLevel = 15;
constexpr float HoverBoundsHeight = 70.f;
constexpr float EonHoverHeight = 32.f;
constexpr double EonCapeWaveRate = 0.0034;
constexpr float EonCapeWaveLag = 0.92f;
constexpr float EonCapePitch[] = {13.f, 21.f, 25.f};
constexpr float EonCapeTwist[] = {5.f, 8.f, 11.f};
constexpr float EonCapeWindPitch = 20.f;
constexpr int EonCapeRoot = 60;
constexpr std::string_view EonCapeBones[] = {"Eon Cape 1", "Eon Cape 2", "Eon Cape 3"};

void RotateBoneChain(std::span<vec34_t> chain, const vec3_t angles)
{
    const auto& root = chain.front();
    vec34_t rotation, inverse{}, turnedRoot, bend;
    AngleMatrix(angles, rotation);

    // Model-space bones are unscaled. World-space bones have a uniform scale.
    const float scaleSquared = VectorDotProduct(root[0], root[0]);
    if (scaleSquared <= 0.f)
        return;
    const vec3_t pivot = {root[0][3], root[1][3], root[2][3]};
    for (int row = 0; row < 3; ++row)
    {
        for (int column = 0; column < 3; ++column)
            inverse[row][column] = root[column][row] / scaleSquared;
        inverse[row][3] = -VectorDotProduct(inverse[row], pivot);
    }
    R_ConcatTransforms(root, rotation, turnedRoot);
    R_ConcatTransforms(turnedRoot, inverse, bend);
    for (auto& bone : chain)
    {
        vec34_t result;
        R_ConcatTransforms(bend, bone, result);
        std::memcpy(bone, result, sizeof(result));
    }
}

constexpr unsigned char ShowcaseExcellentFlags = 0x3F;
// These are cosmetic client parts. No item is created in a player's inventory.
void EquipShowcasePart(PART_t& part, int model)
{
    part.Type = model;
    part.Level = ShowcaseLevel;
    part.ExcellentFlags = ShowcaseExcellentFlags;
    part.AncientDiscriminator = 0;
}
} // namespace

namespace Engine::Object::ServiceNpcs
{
CHARACTER* Create(int key, EMonsterModelType model, unsigned char x, unsigned char y)
{
    OpenMonsterModel(model);
    CHARACTER* character = CreateCharacter(key, MODEL_MONSTER01 + static_cast<int>(model), x, y);
    character->NotRotateOnMagicHit = true;
    return character;
}
bool TryGetEonNameAnchor(const OBJECT& object, vec3_t position)
{
    if (object.Kind != KIND_NPC || object.Type != Data::Monsters::ServiceNpcPresentation::EonBodyModel ||
        object.Pose.Type != object.Type || object.BoneTransform == nullptr)
        return false;

    // Both private models share the head pivot. The topknot reaches 26 units above it.
    constexpr int HeadBone = 20;
    constexpr float TopknotAndGap = 31.f;
    const auto& head = object.BoneTransform[HeadBone];
    for (int axis = 0; axis < 3; ++axis)
        position[axis] = object.Pose.World ? head[axis][3] : object.Position[axis] + head[axis][3] * object.Scale;
    position[2] += TopknotAndGap * object.Scale;
    return true;
}

void UpdateEonHover(CHARACTER& character)
{
    OBJECT& object = character.Object;
    if (object.Type != Data::Monsters::ServiceNpcPresentation::EonBodyModel || object.Kind != KIND_NPC ||
        character.MonsterIndex != MONSTER_MARTIAL_EMPEROR_EON || character.Dead)
        return;

    const float ground = RequestTerrainHeight(object.Position[0], object.Position[1]);
    // The hovering clip supplies the bob. The cape wind still changes between identical clip poses.
    object.Position[2] = ground + object.Scale * EonHoverHeight;
    Engine::Object::Pose::Invalidate(&object);
}

void ApplyEonPose(const OBJECT& object, const BMD& model, vec34_t* bones)
{
    if (object.Type != Data::Monsters::ServiceNpcPresentation::EonBodyModel || object.Kind != KIND_NPC ||
        bones == nullptr || model.Bones == nullptr)
        return;

    if (model.NumBones < EonCapeRoot + std::ssize(EonCapeBones))
        return;

    // The same environment wind used by player cloth drives the private cape rig in both model formats.
    const float wind = std::clamp(CPhysicsManager::s_fWind, 0.f, 1.f);
    const float wave = static_cast<float>(WorldTime * EonCapeWaveRate);
    const auto cape = std::span<vec34_t>(bones + EonCapeRoot, std::size(EonCapeBones));
    for (std::size_t joint = 0; joint < cape.size(); ++joint)
    {
        const auto& bone = model.Bones[EonCapeRoot + joint];
        if (bone.Dummy || std::string_view(bone.Name, strnlen(bone.Name, sizeof(bone.Name))) != EonCapeBones[joint])
            return;
    }
    const float windPitch = EonCapeWindPitch * wind / static_cast<float>(cape.size());
    for (std::size_t joint = 0; joint < cape.size(); ++joint)
    {
        const float phase = wave - static_cast<float>(joint) * EonCapeWaveLag;
        const vec3_t angles = {windPitch + EonCapePitch[joint] * std::sin(phase), EonCapeTwist[joint] * std::cos(phase),
                               0.f};
        RotateBoneChain(cape.subspan(joint), angles);
    }
}

bool HasTownHover(const CHARACTER* character)
{
    return character->Object.Kind == KIND_NPC && character->MonsterIndex == MONSTER_LEO_THE_HELPER;
}

CHARACTER* CreateLeo(int key, unsigned char x, unsigned char y)
{
    // A merged monster mesh cannot render each item's level/excellent shaders or a linked wing.
    // Use the same player equipment path as the visual reference, retaining NPC kind in Setting_Monster.
    CHARACTER* character = CreateCharacter(key, MODEL_PLAYER, x, y);
    character->Class = CLASS_BLADEMASTER;
    character->SkinIndex = SKIN_CLASS_BLADEMASTER;
    EquipShowcasePart(character->BodyPart[BODYPART_HELM], MODEL_BLACK_DRAGON_HELM);
    EquipShowcasePart(character->BodyPart[BODYPART_ARMOR], MODEL_BLACK_DRAGON_ARMOR);
    EquipShowcasePart(character->BodyPart[BODYPART_PANTS], MODEL_BLACK_DRAGON_PANTS);
    EquipShowcasePart(character->BodyPart[BODYPART_GLOVES], MODEL_BLACK_DRAGON_GLOVES);
    EquipShowcasePart(character->BodyPart[BODYPART_BOOTS], MODEL_BLACK_DRAGON_BOOTS);
    for (auto& weapon : character->Weapon)
        EquipShowcasePart(weapon, MODEL_SWORD_OF_DESTRUCTION);
    EquipShowcasePart(character->Wing, MODEL_WING_OF_STORM);
    character->NotRotateOnMagicHit = true;
    SetCharacterScale(character);
    SetAction(&character->Object, PLAYER_STOP_FLY);
    character->Object.BoundingBoxMax[2] += HoverBoundsHeight;
    return character;
}
CHARACTER* CreateAria(int key, unsigned char x, unsigned char y)
{
    CHARACTER* character = Create(key, MONSTER_MODEL_SERVICE_ARIA, x, y);
    OpenMonsterModel(MONSTER_MODEL_SERVICE_ARIA_WINGS);
    EquipShowcasePart(character->Wing, Data::Monsters::ServiceNpcPresentation::AriaWingModel);
    character->Object.BlendMesh = Data::Monsters::ServiceNpcPresentation::AriaHaloMesh;
    return character;
}

bool HasDisplayWing(const CHARACTER* character)
{
    return character->Object.Kind == KIND_NPC && character->MonsterIndex == MONSTER_CREATOR_GODDESS_ARIA &&
           character->Object.Type == Data::Monsters::ServiceNpcPresentation::AriaBodyModel &&
           character->Wing.Type == Data::Monsters::ServiceNpcPresentation::AriaWingModel;
}

bool PrepareDisplayWing(CHARACTER* character)
{
    if (!HasDisplayWing(character))
        return false;
    constexpr unsigned char BackBone = 47;
    constexpr float FlyingWingSpeed = 0.3f;
    character->Wing.LinkBone = BackBone;
    character->Wing.PlaySpeed = FlyingWingSpeed;
    return true;
}
} // namespace Engine::Object::ServiceNpcs
