#include <doctest.h>

#include "Render/RmlUi/RmlUiTextInputHandler.h"

#include <RmlUi/Core.h>
#include <RmlUi/Core/Elements/ElementFormControlInput.h>
#include <RmlUi/Core/TextInputContext.h>

namespace
{
struct NullRenderer : Rml::RenderInterface
{
    Rml::CompiledGeometryHandle CompileGeometry(Rml::Span<const Rml::Vertex>, Rml::Span<const int>) override { return 1; }
    void RenderGeometry(Rml::CompiledGeometryHandle, Rml::Vector2f, Rml::TextureHandle) override {}
    void ReleaseGeometry(Rml::CompiledGeometryHandle) override {}
    Rml::TextureHandle LoadTexture(Rml::Vector2i&, const Rml::String&) override { return 0; }
    Rml::TextureHandle GenerateTexture(Rml::Span<const Rml::byte>, Rml::Vector2i) override { return 1; }
    void ReleaseTexture(Rml::TextureHandle) override {}
    void EnableScissorRegion(bool) override {}
    void SetScissorRegion(Rml::Rectanglei) override {}
};

// Capture the actual widget context only to set a deterministic caret without a font/layout.
// All text changes and focus notifications still pass through real RmlUi widgets.
struct CapturedHandler : Rml::TextInputHandler
{
    RmlUiTextInputHandler editor;
    Rml::TextInputContext* active = nullptr;

    void OnActivate(Rml::TextInputContext* context) override
    {
        active = context;
        editor.OnActivate(context);
    }
    void OnDeactivate(Rml::TextInputContext* context) override
    {
        editor.OnDeactivate(context);
        if (active == context)
            active = nullptr;
    }
    void OnDestroy(Rml::TextInputContext* context) override
    {
        editor.OnDestroy(context);
        if (active == context)
            active = nullptr;
    }
};

struct Fields
{
    NullRenderer renderer;
    CapturedHandler handler;
    Rml::Context* context = nullptr;
    Rml::ElementDocument* document = nullptr;

    Fields()
    {
        Rml::SetRenderInterface(&renderer);
        REQUIRE(Rml::Initialise());
        Rml::SetTextInputHandler(&handler);
        context = Rml::CreateContext("ime-focus", {320, 240});
        REQUIRE(context != nullptr);
        document = CreateDocument();
    }

    ~Fields()
    {
        Rml::Shutdown();
        Rml::SetTextInputHandler(nullptr);
        Rml::SetRenderInterface(nullptr);
    }

    Rml::ElementDocument* CreateDocument()
    {
        auto* doc = context->LoadDocumentFromMemory(
            "<rml><head/><body><input id='first' type='text'/><input id='second' type='text'/></body></rml>");
        REQUIRE(doc != nullptr);
        doc->Show();
        return doc;
    }

    Rml::ElementFormControlInput* Field(const char* id)
    {
        auto* field = dynamic_cast<Rml::ElementFormControlInput*>(document->GetElementById(id));
        REQUIRE(field != nullptr);
        return field;
    }

    void Focus(const char* id, int caret)
    {
        REQUIRE(Field(id)->Focus());
        REQUIRE(handler.active != nullptr);
        handler.active->SetCursorPosition(caret);
    }

    void Edit(const char* text, int cursor)
    {
        SDL_TextEditingEvent event{};
        event.type = SDL_EVENT_TEXT_EDITING;
        event.text = text;
        event.start = cursor;
        handler.editor.HandleEdit(event);
    }
};
} // namespace

TEST_CASE("IME preedit updates replace only the current field composition [ui][rmlui][ime]")
{
    Fields fields;
    fields.Field("first")->SetValue("A");
    fields.Focus("first", 1);
    fields.Edit("ni", 2);
    fields.Edit("nih", 3);
    CHECK(fields.Field("first")->GetValue() == "Anih");
    fields.Edit("", 0);
    fields.context->ProcessTextInput("你好");
    CHECK(fields.Field("first")->GetValue() == "A你好");
}

TEST_CASE("switching fields cannot overwrite a Chinese whisper target [ui][rmlui][ime]")
{
    Fields fields;
    fields.Field("first")->SetValue("A");
    fields.Field("second")->SetValue("目标玩家");
    fields.Focus("first", 1);
    fields.Edit("ni", 2);
    fields.Focus("second", 4);
    CHECK(fields.Field("first")->GetValue() == "A");
    fields.Edit("hao", 3);
    CHECK(fields.Field("second")->GetValue() == "目标玩家hao");
    fields.Edit("", 0);
    fields.context->ProcessTextInput("好");
    CHECK(fields.Field("second")->GetValue() == "目标玩家好");
}

TEST_CASE("an empty editing event after a focus switch preserves existing text [ui][rmlui][ime]")
{
    Fields fields;
    fields.Field("first")->SetValue("A");
    fields.Field("second")->SetValue("目标玩家");
    fields.Focus("first", 1);
    fields.Edit("ni", 2);
    fields.Focus("second", 4);
    fields.Edit("", 0);
    CHECK(fields.Field("second")->GetValue() == "目标玩家");
}

TEST_CASE("refocusing the same field starts at its new caret [ui][rmlui][ime]")
{
    Fields fields;
    fields.Field("first")->SetValue("A");
    fields.Focus("first", 1);
    fields.Edit("ni", 2);
    fields.Field("first")->Blur();
    CHECK(fields.Field("first")->GetValue() == "A");
    fields.Focus("first", 0);
    fields.Edit("hao", 3);
    CHECK(fields.Field("first")->GetValue() == "haoA");
}

TEST_CASE("document destruction does not transfer IME state to its replacement [ui][rmlui][ime]")
{
    Fields fields;
    fields.Field("first")->SetValue("A");
    fields.Focus("first", 1);
    fields.Edit("ni", 2);
    fields.document->Close();
    fields.context->Update();
    fields.document = fields.CreateDocument();
    fields.Field("first")->SetValue("目标玩家");
    fields.Focus("first", 4);
    fields.Edit("hao", 3);
    CHECK(fields.Field("first")->GetValue() == "目标玩家hao");
}

TEST_CASE("late destruction of another document preserves the active composition [ui][rmlui][ime]")
{
    Fields fields;
    fields.Focus("first", 0);
    auto* oldDocument = fields.document;
    fields.document = fields.CreateDocument();
    fields.Field("first")->SetValue("B");
    fields.Focus("first", 1);
    fields.Edit("hao", 3);
    oldDocument->Close();
    fields.context->Update();
    fields.Edit("haode", 5);
    CHECK(fields.Field("first")->GetValue() == "Bhaode");
}

TEST_CASE("repeated activation of the same context preserves its preedit range [ui][rmlui][ime]")
{
    Fields fields;
    fields.Field("first")->SetValue("A");
    fields.Focus("first", 1);
    fields.Edit("ni", 2);
    fields.handler.editor.OnActivate(fields.handler.active);
    fields.Edit("nih", 3);
    CHECK(fields.Field("first")->GetValue() == "Anih");
}
