#include <doctest.h>

#include "UI/RmlBridge/RmlTextInputActions.h"

#include <RmlUi/Core.h>

namespace
{
struct NullRenderer : Rml::RenderInterface
{
    Rml::CompiledGeometryHandle CompileGeometry(Rml::Span<const Rml::Vertex>, Rml::Span<const int>) override
    {
        return 1;
    }
    void RenderGeometry(Rml::CompiledGeometryHandle, Rml::Vector2f, Rml::TextureHandle) override {}
    void ReleaseGeometry(Rml::CompiledGeometryHandle) override {}
    Rml::TextureHandle LoadTexture(Rml::Vector2i&, const Rml::String&) override
    {
        return 0;
    }
    Rml::TextureHandle GenerateTexture(Rml::Span<const Rml::byte>, Rml::Vector2i) override
    {
        return 1;
    }
    void ReleaseTexture(Rml::TextureHandle) override {}
    void EnableScissorRegion(bool) override {}
    void SetScissorRegion(Rml::Rectanglei) override {}
};

struct Fields
{
    NullRenderer renderer;
    Rml::Context* context = nullptr;
    Rml::ElementDocument* document = nullptr;

    Fields()
    {
        Rml::SetRenderInterface(&renderer);
        REQUIRE(Rml::Initialise());
        context = Rml::CreateContext("input-submit", {320, 240});
        REQUIRE(context != nullptr);
        document = context->LoadDocumentFromMemory(
            "<rml><head></head><body><input id='message' type='text'/><input id='other' type='text'/></body></rml>");
        REQUIRE(document != nullptr);
        document->Show();
        REQUIRE(document->GetElementById("message")->Focus());
    }

    ~Fields()
    {
        Rml::Shutdown();
        Rml::SetRenderInterface(nullptr);
    }
};
} // namespace

TEST_CASE("a text field consumes Enter but its window receives one deferred submission [ui][rmlui][input]")
{
    Fields fields;
    UI::RmlBridge::TextInputActions submit;
    submit.AttachTo(fields.document);
    fields.context->ProcessTextInput("hello");
    CHECK_FALSE(submit.ConsumeSubmit());
    CHECK_FALSE(fields.context->ProcessKeyDown(Rml::Input::KI_RETURN, 0));
    CHECK(submit.ConsumeSubmit());
    CHECK_FALSE(submit.ConsumeSubmit());
    fields.context->ProcessKeyUp(Rml::Input::KI_RETURN, 0);
    CHECK_FALSE(submit.ConsumeSubmit());
}

TEST_CASE("keypad Enter and the other focused field submit through the same document [ui][rmlui][input]")
{
    Fields fields;
    UI::RmlBridge::TextInputActions submit;
    submit.AttachTo(fields.document);
    REQUIRE(fields.document->GetElementById("other")->Focus());
    fields.context->ProcessKeyDown(Rml::Input::KI_NUMPADENTER, 0);
    CHECK(submit.ConsumeSubmit());
    fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0);
    CHECK_FALSE(submit.ConsumeSubmit());
}

TEST_CASE("closing a window discards a deferred text submission [ui][rmlui][input]")
{
    Fields fields;
    UI::RmlBridge::TextInputActions submit;
    submit.AttachTo(fields.document);
    fields.context->ProcessKeyDown(Rml::Input::KI_RETURN, 0);
    submit.Reset();
    CHECK_FALSE(submit.ConsumeSubmit());
    submit.AttachTo(nullptr);
    fields.context->ProcessKeyDown(Rml::Input::KI_RETURN, 0);
    CHECK_FALSE(submit.ConsumeSubmit());
}

TEST_CASE("document destruction clears pending submission before attaching a replacement [ui][rmlui][input]")
{
    Fields fields;
    UI::RmlBridge::TextInputActions submit;
    submit.AttachTo(fields.document);
    fields.context->ProcessKeyDown(Rml::Input::KI_RETURN, 0);
    fields.document->Close();
    fields.context->Update();
    CHECK_FALSE(submit.ConsumeSubmit());
    auto* replacement = fields.context->LoadDocumentFromMemory(
        "<rml><head></head><body><input id='message' type='text'/></body></rml>");
    REQUIRE(replacement != nullptr);
    submit.AttachTo(replacement);
    replacement->Show();
    REQUIRE(replacement->GetElementById("message")->Focus());
    fields.context->ProcessKeyDown(Rml::Input::KI_RETURN, 0);
    CHECK(submit.ConsumeSubmit());
}

TEST_CASE("a text field consumes Escape but its window receives one deferred cancellation [ui][rmlui][input]")
{
    Fields fields;
    UI::RmlBridge::TextInputActions actions;
    actions.AttachTo(fields.document);
    CHECK_FALSE(fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0));
    CHECK(actions.ConsumeCancel());
    CHECK_FALSE(actions.ConsumeCancel());
    CHECK_FALSE(actions.ConsumeSubmit());
    fields.context->ProcessKeyUp(Rml::Input::KI_ESCAPE, 0);
    CHECK_FALSE(actions.ConsumeCancel());
}

TEST_CASE("reset detach and document replacement discard cancellation [ui][rmlui][input]")
{
    Fields fields;
    UI::RmlBridge::TextInputActions actions;
    actions.AttachTo(fields.document);
    fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0);
    actions.Reset();
    CHECK_FALSE(actions.ConsumeCancel());
    fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0);
    actions.AttachTo(nullptr);
    CHECK_FALSE(actions.ConsumeCancel());
    fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0);
    CHECK_FALSE(actions.ConsumeCancel());
    actions.AttachTo(fields.document);
    fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0);
    fields.document->Close();
    fields.context->Update();
    CHECK_FALSE(actions.ConsumeCancel());
    auto* replacement = fields.context->LoadDocumentFromMemory(
        "<rml><head></head><body><input id='message' type='text'/></body></rml>");
    REQUIRE(replacement != nullptr);
    actions.AttachTo(replacement);
    replacement->Show();
    REQUIRE(replacement->GetElementById("message")->Focus());
    fields.context->ProcessKeyDown(Rml::Input::KI_ESCAPE, 0);
    CHECK(actions.ConsumeCancel());
}
