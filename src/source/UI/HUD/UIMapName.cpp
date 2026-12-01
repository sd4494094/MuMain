//*****************************************************************************
// File: UIMapName.cpp
//*****************************************************************************

#include "stdafx.h"
#include "UIMapName.h"
#include "World/MapInfra/MapManager.h"
#include "UI/HUD/MapNameOrnament.h"
#include "UI/RmlBridge/RmlDocumentVisibility.h"
#include "UI/RmlBridge/RmlSyncField.h"
#include "Core/Utilities/StringUtils.h"
#include "I18N/All.h"

#include <algorithm>

#ifdef ASG_ADD_GENS_SYSTEM
#include "Engine/Object/ZzzInventory.h"
#endif // ASG_ADD_GENS_SYSTEM

#define UIMN_SHOW_TIME 5000
#define UIMN_ALPHA_VARIATION 0.015f

CUIMapName::CUIMapName()
{
    I18N::RegisterLocaleObserver(&CUIMapName::OnLocaleChanged, this);
}

CUIMapName::~CUIMapName()
{
    I18N::UnregisterLocaleObserver(&CUIMapName::OnLocaleChanged, this);
}

void CUIMapName::OnLocaleChanged(void* context) noexcept
{
    static_cast<CUIMapName*>(context)->RefreshName();
}

void CUIMapName::RefreshName()
{
    using UI::MapName::MapNameRmlModel;
    const auto* name = gMapManager.FindMapName(gMapManager.WorldActive);
    SyncField(m_RmlView.Binder(), &MapNameRmlModel::mapName, "map_name",
              name != nullptr ? StringUtils::WideToNarrow(name) : Rml::String());
    SyncField(m_RmlView.Binder(), &MapNameRmlModel::language, "language", Rml::String(I18N::GetCurrentLocale()));
    SyncField(m_RmlView.Binder(), &MapNameRmlModel::strifeText, "strife_text",
              StringUtils::WideToNarrow(I18N::Game::BattleZone));
    RefreshIcon();
}

namespace
{
Rml::String ArtStyle(const UI::MapName::MapArtRect& rect)
{
    return Rml::CreateString("left: %gdp; top: %gdp; width: %gdp; height: %gdp;", rect.x, rect.y, rect.width,
                             rect.height);
}
} // namespace

void CUIMapName::RefreshIcon()
{
    using UI::MapName::MapNameRmlModel;
    const auto* icon = UI::MapName::GetMapNameOrnament().FindIcon(gMapManager.WorldActive);
    auto& binder = m_RmlView.Binder();
    const auto originalTitle =
        icon != nullptr && m_RmlView.GetModel().language == "zh-CN" ? icon->originalTitleZhCn : Rml::String{};
    const bool useOriginalTitle = !originalTitle.empty();
    SyncField(binder, &MapNameRmlModel::originalTitle, "original_title", originalTitle);
    const bool useOrnament = icon != nullptr && !icon->originalTitleOnly && !useOriginalTitle;
    SyncField(binder, &MapNameRmlModel::icon, "icon", useOrnament);
    SyncField(binder, &MapNameRmlModel::sharedSwirls, "shared_swirls",
              !useOriginalTitle && (!useOrnament || !icon->includesSwirls));
    if (!useOriginalTitle && !useOrnament)
        return;
    if (useOriginalTitle)
    {
        SyncField(binder, &MapNameRmlModel::originalTitleSource, "original_title_source",
                  Rml::CreateString("/%s/%s.tga", UI::MapName::OriginalTitleDirectory, icon->image.c_str()));
        const auto dimension = [hasRect = icon->originalTitleRect.has_value()](float value)
        { return hasRect ? Rml::CreateString("%gdp", value) : Rml::String{}; };
        const auto rect = icon->originalTitleRect.value_or(UI::MapName::MapArtRect{});
        SyncField(binder, &MapNameRmlModel::originalTitleLeft, "original_title_left", dimension(rect.x));
        SyncField(binder, &MapNameRmlModel::originalTitleTop, "original_title_top", dimension(rect.y));
        SyncField(binder, &MapNameRmlModel::originalTitleWidth, "original_title_width", dimension(rect.width));
        SyncField(binder, &MapNameRmlModel::originalTitleHeight, "original_title_height", dimension(rect.height));
        return;
    }
    SyncField(binder, &MapNameRmlModel::iconSource, "icon_source",
              Rml::CreateString("/%s/%s.tga", UI::MapName::OrnamentDirectory, icon->image.c_str()));
    SyncField(binder, &MapNameRmlModel::iconStyle, "icon_style", ArtStyle(icon->ornamentRect));
}

void CUIMapName::Init()
{
    m_eState = HIDE;
    m_dwOldTime = ::timeGetTime();
    m_dwDeltaTickSum = 0;
    m_fAlpha = 1.0f;
#ifdef ASG_ADD_GENS_SYSTEM
    m_bStrife = false;
#endif // ASG_ADD_GENS_SYSTEM
}

void CUIMapName::ShowMapName()
{
    m_eState = FADEIN;
    m_fAlpha = 0.2f;
    m_dwDeltaTickSum = 0;

    RefreshName();
    if (gMapManager.WorldActive == WD_40AREA_FOR_GM || m_RmlView.GetModel().mapName.empty())
    {
        m_eState = HIDE;
        return;
    }

#ifdef ASG_ADD_GENS_SYSTEM
    m_bStrife = ::IsStrifeMap(gMapManager.WorldActive);
#endif // ASG_ADD_GENS_SYSTEM
}

void CUIMapName::Update()
{
    DWORD dwNowTime = ::timeGetTime();
    DWORD dwDeltaTick = dwNowTime - m_dwOldTime;

    switch (m_eState)
    {
    case FADEIN:
        m_fAlpha += UIMN_ALPHA_VARIATION;
        if (1.0f <= m_fAlpha)
        {
            m_eState = SHOW;
            m_fAlpha = 1.0f;
        }
        break;

    case SHOW:
        m_dwDeltaTickSum += dwDeltaTick;
        if (m_dwDeltaTickSum > UIMN_SHOW_TIME)
        {
            m_eState = FADEOUT;
            m_dwDeltaTickSum = 0;
        }
        break;

    case FADEOUT:
        m_fAlpha -= UIMN_ALPHA_VARIATION;
        if (0.0f >= m_fAlpha)
        {
            m_eState = HIDE;
            m_fAlpha = 0.0f;
        }
        break;
    // The other values, listed without a default: a value added later fails the build here.
    case HIDE:
        break;
    }

    m_dwOldTime = dwNowTime;
}

void CUIMapName::Render()
{
    Update();
    BuildRmlUi();
    SyncView();
}

void CUIMapName::BindRmlModel(Rml::DataModelConstructor& c, UI::MapName::MapNameRmlModel& model)
{
    c.Bind("alpha", &model.alpha);
    c.Bind("map_name", &model.mapName);
    c.Bind("language", &model.language);
    c.Bind("icon", &model.icon);
    c.Bind("shared_swirls", &model.sharedSwirls);
    c.Bind("icon_source", &model.iconSource);
    c.Bind("icon_style", &model.iconStyle);
    c.Bind("original_title", &model.originalTitle);
    c.Bind("original_title_source", &model.originalTitleSource);
    c.Bind("original_title_left", &model.originalTitleLeft);
    c.Bind("original_title_top", &model.originalTitleTop);
    c.Bind("original_title_width", &model.originalTitleWidth);
    c.Bind("original_title_height", &model.originalTitleHeight);
    c.Bind("strife", &model.strife);
    c.Bind("strife_text", &model.strifeText);
}

void CUIMapName::BuildRmlUi()
{
    m_RmlView.Ensure();
}

void CUIMapName::SyncView()
{
    if (m_RmlView.Document() == nullptr)
        return;

    const bool visible = HIDE != m_eState;
    UI::RmlBridge::SyncDocumentVisibilityBehind(m_RmlView.Document(), visible);
    if (!visible)
        return;

    using UI::MapName::MapNameRmlModel;
    SyncField(m_RmlView.Binder(), &MapNameRmlModel::alpha, "alpha", std::clamp(m_fAlpha, 0.0f, 1.0f));
#ifdef ASG_ADD_GENS_SYSTEM
    SyncField(m_RmlView.Binder(), &MapNameRmlModel::strife, "strife", m_bStrife);
#endif // ASG_ADD_GENS_SYSTEM
}
