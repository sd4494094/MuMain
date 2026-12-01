#include "stdafx.h"

#include "ServiceNpcEffects.h"
#include "ServiceNpcHalo.h"
#include "Render/Renderer/MuRenderer.h"
#include "Camera/CameraState.h"
#include "Engine/Object/ZzzCharacter.h"
#include "Engine/Object/CharacterAttachments.h"

#include "Data/GameData/MonsterData/ServiceNpcPresentation.h"
#include "Render/Effects/ZzzEffect.h"
#include "Render/Models/ZzzBMD.h"

#include <numbers>
#include <utility>

namespace
{
namespace Presentation = Data::Monsters::ServiceNpcPresentation;
constexpr int HaloLightCount = 8;
constexpr float HaloRadius = 19.f;
constexpr float HaloPulseRate = 0.001f;
constexpr float HaloBaseBrightness = 0.85f;
constexpr float HaloBrightnessRange = 0.1f;
constexpr float HaloSpriteScale = 0.45f;
constexpr float HaloStarScale = 0.16f;
constexpr float HaloOrbitRate = 0.00015f;
constexpr float ArmorSpriteScale = 0.22f;
constexpr float ArmorStarScale = 0.1f;
constexpr float WingSpriteScale = 0.45f;
constexpr float WingStarScale = 0.26f;
// Chest, upper arms and forearms; avoid the neck and central clavicle anchors beside the face.
constexpr int ArmorLightBones[] = {17, 26, 35, 27, 36};
constexpr int WingLightBones[] = {5, 8, 18, 19, 23, 25, 27, 38};
constexpr int WingStarBones[] = {4, 13, 26, 32};

void SpawnEonCapeLights(OBJECT* object, BMD* model, float phase)
{
    // A short sweep down the animated cape, with two low-intensity clasp glints.
    const int first = model->FindBone("Eon Cape 1");
    const int middle = model->FindBone("Eon Cape 2");
    const int hem = model->FindBone("Eon Cape 3");
    if (first < 0 || middle < 0 || hem < 0)
        return;

    vec3_t gold = {1.f, 0.74f, 0.30f};
    for (float side : {-1.f, 1.f})
    {
        vec3_t local = {side * 20.f, 2.f, -7.f};
        vec3_t position;
        model->TransformPosition(object->BoneTransform[first], local, position, true);
        CreateSprite(BITMAP_SHINY + 1, position, 0.30f, gold, object);
    }

    const float travel = (1.f - std::cos(phase)) * 0.5f;
    vec3_t start = {0.f, 4.f, 0.f};
    vec3_t upper, lower, position;
    model->TransformPosition(object->BoneTransform[middle], start, upper, true);
    model->TransformPosition(object->BoneTransform[hem], start, lower, true);
    for (int axis = 0; axis < 3; ++axis)
        position[axis] = upper[axis] + travel * (lower[axis] - upper[axis]);
    vec3_t jade = {0.33f, 0.94f, 0.65f};
    CreateSprite(BITMAP_LIGHT, position, 0.63f, jade, object);
    CreateSprite(BITMAP_LIGHT, lower, 0.38f, gold, object);
}

void SpawnEonEquipmentLights(OBJECT* object, BMD* model, float phase)
{
    constexpr std::pair<const char*, const char*> Anchors[] = {
        {"Bip01 R UpperArm", "Bip01 R Hand"},
        {"Bip01 L UpperArm", "Bip01 L Hand"},
    };
    constexpr float DegreesPerRadian = 180.f / std::numbers::pi_v<float>;
    const float pulse = 0.75f + 0.25f * std::cos(phase);
    vec3_t origin = {};
    vec3_t gold = {0.98f, 0.62f, 0.25f};
    vec3_t jade = {0.42f, 0.98f, 0.73f};

    for (const auto& [shoulderName, handName] : Anchors)
    {
        const int shoulder = model->FindBone(shoulderName);
        const int hand = model->FindBone(handName);
        if (shoulder >= 0)
        {
            vec3_t position;
            model->TransformPosition(object->BoneTransform[shoulder], origin, position, true);
            CreateSprite(BITMAP_LIGHT, position, 0.52f * pulse, gold, object);
        }
        if (hand >= 0)
        {
            vec3_t position;
            model->TransformPosition(object->BoneTransform[hand], origin, position, true);
            CreateSprite(BITMAP_LIGHT, position, 0.60f * pulse, jade, object);
            CreateSprite(BITMAP_SHINY + 1, position, 0.29f, gold, object, phase * DegreesPerRadian);
        }
    }
}

void SpawnEonAura(OBJECT* object, float phase)
{
    constexpr int TrailSamples = 5;
    constexpr float Radius = 62.f;
    constexpr float BaseHeight = 64.f;
    constexpr float Rise = 13.f;
    constexpr float ArcStep = 0.14f;
    constexpr float Pi = std::numbers::pi_v<float>;

    // Two staggered arcs share the sprite queue with the town NPC effects.
    for (int arc = 0; arc < 2; ++arc)
    {
        for (int sample = 0; sample < TrailSamples; ++sample)
        {
            const float fade = 1.f - sample / static_cast<float>(TrailSamples);
            const float angle = phase + arc * Pi - sample * ArcStep;
            vec3_t position = {object->Position[0] + object->Scale * Radius * std::cos(angle),
                               object->Position[1] + object->Scale * Radius * std::sin(angle),
                               object->Position[2] + object->Scale * (BaseHeight + Rise * std::sin(angle + arc))};
            vec3_t light = {0.20f * fade, 0.71f * fade, 0.53f * fade};
            if (arc == 1)
                Vector((0.70f + 0.17f * fade) * fade, 0.52f * fade, (0.28f + 0.28f * (1.f - fade)) * fade, light);
            CreateSprite(BITMAP_LIGHT, position, 0.20f + 0.22f * fade, light, object);
            if (sample == 0)
            {
                vec3_t highlight = {0.78f, 0.62f, 0.91f};
                CreateSprite(BITMAP_SHINY + 1, position, 0.17f, highlight, object);
            }
        }
    }
}

void SpawnHaloLights(OBJECT* object, BMD* model)
{
    const float orbit = WorldTime * HaloOrbitRate;
    vec3_t gold = {0.75f, 0.67f, 0.5f};
    vec3_t white = {0.8f, 0.75f, 0.9f};
    for (int index = 0; index < HaloLightCount; ++index)
    {
        const float angle = orbit + index * (2.f * std::numbers::pi_v<float> / HaloLightCount);
        // Matches the private asset's overhead ring in halo-bone XY; the bone supplies its tilt.
        vec3_t local = {HaloRadius * std::sin(angle), HaloRadius * std::cos(angle), 0.f};
        vec3_t position;
        model->TransformPosition(object->BoneTransform[Presentation::AriaHaloBone], local, position, true);
        CreateSprite(BITMAP_LIGHT, position, HaloSpriteScale, gold, object);
        if (index % 2 == 0)
            CreateSprite(BITMAP_SHINY + 1, position, HaloStarScale, white, object, angle);
    }
}

void SpawnArmorLights(OBJECT* object, BMD* model)
{
    vec3_t local = {};
    vec3_t platinum = {0.65f, 0.6f, 0.72f};
    vec3_t violet = {0.45f, 0.32f, 0.6f};
    for (const int bone : ArmorLightBones)
    {
        vec3_t position;
        model->TransformPosition(object->BoneTransform[bone], local, position, true);
        CreateSprite(BITMAP_LIGHT, position, ArmorSpriteScale, violet, object);
        CreateSprite(BITMAP_SHINY + 1, position, ArmorStarScale, platinum, object);
    }
}
} // namespace

namespace Render::Characters::ServiceNpcEffects
{
bool Update(CHARACTER* character, OBJECT* object, BMD* model)
{
    if (character->MonsterIndex == MONSTER_MARTIAL_EMPEROR_EON && object->Kind == KIND_NPC &&
        object->Type == Presentation::EonBodyModel)
    {
        if (object->BoneTransform != nullptr && model->NumMeshs > 0)
        {
            constexpr float OrbitPeriodMs = 4300.f;
            constexpr float FullTurn = 2.f * std::numbers::pi_v<float>;
            const float phase = std::fmod(WorldTime, OrbitPeriodMs) * FullTurn / OrbitPeriodMs;
            SpawnEonCapeLights(object, model, phase);
            SpawnEonEquipmentLights(object, model, phase);
            SpawnEonAura(object, phase);
        }
        return true;
    }

    if (character->MonsterIndex != MONSTER_CREATOR_GODDESS_ARIA || object->Kind != KIND_NPC ||
        object->Type != Presentation::AriaBodyModel)
        return false;
    if (object->BoneTransform == nullptr || model->NumBones <= Presentation::AriaHaloBone ||
        model->NumMeshs <= Presentation::AriaHaloMesh)
        return true;
    object->BlendMesh = Presentation::AriaHaloMesh;
    object->BlendMeshLight = HaloBaseBrightness + HaloBrightnessRange * std::sin(WorldTime * HaloPulseRate);
    SpawnArmorLights(object, model);
    return true;
}

bool UpdateHaloForView(CHARACTER* character, OBJECT* object, BMD* model, const CameraState& camera)
{
    if (character->MonsterIndex != MONSTER_CREATOR_GODDESS_ARIA)
        return false;
    // This is the update's next draw plan. Find() only sees the current draw frame.
    const Engine::Object::Attachments::Slot* wing = nullptr;
    Engine::Object::Attachments::ForEachPlanned(character,
                                                [&](Engine::Object::Attachments::Slot& slot)
                                                {
                                                    if (slot.part == &character->Wing &&
                                                        slot.type == Presentation::AriaWingModel && slot.rightHandItem)
                                                        wing = &slot;
                                                });
    if (!ServiceNpcHalo::Align(*object, *model, object->BoneTransform, camera, false, wing))
        return false;
    const mu::ScopedBloomExclusion classicCharacters;
    SpawnHaloLights(object, model);
    return true;
}

void UpdateHalosForView(const CameraState& camera)
{
    for (int index = 0; index < MAX_CHARACTERS_CLIENT; ++index)
    {
        CHARACTER* character = &CharactersClient[index];
        if (character->MonsterIndex != MONSTER_CREATOR_GODDESS_ARIA || !IsCharacterDrawn(character))
            continue;
        OBJECT* object = &character->Object;
        BMD* model = &Models[object->Type];
        model->BodyScale = object->Scale;
        VectorCopy(object->Position, model->BodyOrigin);
        UpdateHaloForView(character, object, model, camera);
    }
}

void SpawnWing(BMD* model, OBJECT* object, int modelType, vec34_t* bones)
{
    if (modelType != Presentation::AriaWingModel || bones == nullptr ||
        model->NumBones < Presentation::AriaWingBoneCount)
        return;
    // Preserve animated anchors, with a private palette instead of the Illusion wing's red/green lights.
    vec3_t local = {};
    vec3_t platinum = {0.65f, 0.6f, 0.72f};
    vec3_t violet = {0.45f, 0.32f, 0.6f};
    for (const int bone : WingLightBones)
    {
        vec3_t position;
        model->TransformPosition(bones[bone], local, position, true);
        CreateSprite(BITMAP_LIGHT, position, WingSpriteScale, platinum, object);
    }
    for (const int bone : WingStarBones)
    {
        vec3_t position;
        model->TransformPosition(bones[bone], local, position, true);
        CreateSprite(BITMAP_SHINY + 1, position, WingStarScale, violet, object);
    }
}
} // namespace Render::Characters::ServiceNpcEffects
