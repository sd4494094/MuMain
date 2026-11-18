#pragma once

#include <RmlUi_Platform_SDL.h>
#include <optional>

// The SDL backend tracks a composition range, so its state belongs to one focused
// text input context. Keep the backend's event handling and bound its lifetime here.
class RmlUiTextInputHandler final : public Rml::TextInputHandler
{
public:
    void OnActivate(Rml::TextInputContext* inputContext) override;
    void OnDeactivate(Rml::TextInputContext* inputContext) override;
    void OnDestroy(Rml::TextInputContext* inputContext) override;

    void HandleEdit(const SDL_TextEditingEvent& event);

private:
    void Reset();

    std::optional<TextInputMethodEditor_SDL> m_Editor{std::in_place};
    Rml::TextInputContext* m_Context = nullptr;
};
