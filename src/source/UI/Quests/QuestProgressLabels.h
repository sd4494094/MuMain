#pragma once

namespace Rml
{
class DataModelConstructor;
}
namespace mu::ui::window
{
struct QuestProgressRmlModel;
}

namespace UI::Quests::Progress
{
void BindLabels(Rml::DataModelConstructor& constructor, mu::ui::window::QuestProgressRmlModel& model);
}
