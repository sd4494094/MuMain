#include "stdafx.h"
#include "UI/RmlBridge/RmlTextInputActions.h"

#include <RmlUi/Core/Element.h>
#include <RmlUi/Core/Event.h>
#include <RmlUi/Core/Input.h>

#include <utility>

namespace UI::RmlBridge
{
TextInputActions::~TextInputActions()
{
    AttachTo(nullptr);
}

void TextInputActions::AttachTo(Rml::Element* root)
{
    if (m_Root == root)
        return;
    Rml::Element* previous = std::exchange(m_Root, nullptr);
    if (previous != nullptr)
    {
        previous->RemoveEventListener(Rml::EventId::Change, this);
        previous->RemoveEventListener(Rml::EventId::Keydown, this, true);
    }
    m_Root = root;
    Reset();
    if (m_Root != nullptr)
    {
        m_Root->AddEventListener(Rml::EventId::Change, this);
        m_Root->AddEventListener(Rml::EventId::Keydown, this, true);
    }
}

bool TextInputActions::ConsumeSubmit()
{
    return std::exchange(m_Pending, false);
}

bool TextInputActions::ConsumeCancel()
{
    return std::exchange(m_CancelPending, false);
}

void TextInputActions::Reset()
{
    m_Pending = false;
    m_CancelPending = false;
}

void TextInputActions::ProcessEvent(Rml::Event& event)
{
    if (event.GetId() == Rml::EventId::Change && event.GetParameter<bool>("linebreak", false))
        m_Pending = true;
    if (event.GetId() == Rml::EventId::Keydown &&
        event.GetParameter<int>("key_identifier", Rml::Input::KI_UNKNOWN) == Rml::Input::KI_ESCAPE)
        m_CancelPending = true;
}

void TextInputActions::OnDetach(Rml::Element* element)
{
    if (m_Root == element)
    {
        m_Root = nullptr;
        Reset();
    }
}
} // namespace UI::RmlBridge
