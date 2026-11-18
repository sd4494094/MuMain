#include "RmlUiTextInputHandler.h"

void RmlUiTextInputHandler::OnActivate(Rml::TextInputContext* inputContext)
{
    if (m_Context != inputContext)
    {
        if (m_Context)
            OnDeactivate(m_Context);
        else
            Reset();
    }
    m_Context = inputContext;
    m_Editor->OnActivate(inputContext);
}

void RmlUiTextInputHandler::OnDeactivate(Rml::TextInputContext* inputContext)
{
    if (m_Context == inputContext)
    {
        // Cancel the old field's provisional text while its widget is still alive.
        // Resetting only the backend range leaves that text visible after focus moves.
        SDL_TextEditingEvent event{};
        event.type = SDL_EVENT_TEXT_EDITING;
        event.text = "";
        m_Editor->HandleEdit(event);
        Reset();
    }
}

void RmlUiTextInputHandler::OnDestroy(Rml::TextInputContext* inputContext)
{
    if (m_Context == inputContext)
        Reset();
}

void RmlUiTextInputHandler::HandleEdit(const SDL_TextEditingEvent& event)
{
    m_Editor->HandleEdit(event);
}

void RmlUiTextInputHandler::Reset()
{
    m_Editor.emplace();
    m_Context = nullptr;
}
