#pragma once

class CHARACTER;
class OBJECT;

namespace Render::Characters::MuExRider
{
void LoadModels();
void Draw(const CHARACTER& character, const OBJECT& player);
} // namespace Render::Characters::MuExRider
