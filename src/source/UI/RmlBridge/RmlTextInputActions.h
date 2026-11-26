#pragma once

#include <RmlUi/Core/EventListener.h>

namespace UI::RmlBridge
{
// Defers a field's Enter and Escape until the owning window handles its keys.
class TextInputActions final : public Rml::EventListener
{
public:
    TextInputActions() = default;
    ~TextInputActions() override;
    TextInputActions(const TextInputActions&) = delete;
    TextInputActions& operator=(const TextInputActions&) = delete;

    void AttachTo(Rml::Element* root);
    bool ConsumeSubmit();
    bool ConsumeCancel();
    void Reset();
    void ProcessEvent(Rml::Event& event) override;
    void OnDetach(Rml::Element* element) override;

private:
    Rml::Element* m_Root = nullptr;
    bool m_Pending = false;
    bool m_CancelPending = false;
};
} // namespace UI::RmlBridge
