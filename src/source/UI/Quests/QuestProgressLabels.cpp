#include "stdafx.h"
#include "UI/Quests/QuestProgressLabels.h"

#include "Core/Utilities/StringUtils.h"
#include "I18N/All.h"
#include "UI/Quests/QuestProgressRmlModel.h"

#include <RmlUi/Core/DataModelHandle.h>

namespace UI::Quests::Progress
{
void BindLabels(Rml::DataModelConstructor& constructor, mu::ui::window::QuestProgressRmlModel& model)
{
    model.title = StringUtils::WideToNarrow(I18N::Game::Quest);
    model.okLabel = StringUtils::WideToNarrow(I18N::Game::OK);
    model.exitTooltip = StringUtils::WideToNarrow(I18N::Game::Close388);

    constructor.Bind("title", &model.title);
    constructor.Bind("ok_label", &model.okLabel);
    constructor.Bind("exit_tooltip", &model.exitTooltip);
}
} // namespace UI::Quests::Progress
