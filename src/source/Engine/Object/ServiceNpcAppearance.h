#pragma once

#include "Core/Globals/_enum.h"
#include "Core/Math/ZzzMathLib.h"

class BMD;
class CHARACTER;
class OBJECT;

namespace Engine::Object::ServiceNpcs
{
// Names and NPC interaction stay in the common path; appearances use their native rendering path.
CHARACTER* Create(int key, EMonsterModelType model, unsigned char x, unsigned char y);
bool HasTownHover(const CHARACTER* character);
CHARACTER* CreateLeo(int key, unsigned char x, unsigned char y);
CHARACTER* CreateAria(int key, unsigned char x, unsigned char y);
bool TryGetEonNameAnchor(const OBJECT& object, vec3_t position);
void UpdateEonHover(CHARACTER& character);
void ApplyEonPose(const OBJECT& object, const BMD& model, vec34_t* bones);
bool HasDisplayWing(const CHARACTER* character);
bool PrepareDisplayWing(CHARACTER* character);
} // namespace Engine::Object::ServiceNpcs
