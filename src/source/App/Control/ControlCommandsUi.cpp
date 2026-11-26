#include "stdafx.h"
#include "App/Control/ControlCommands.h"

#include "Core/Text/Utf8.h"
#include "Core/Utilities/Log/muConsoleDebug.h"
#include "UI/Core/WindowAccess.h"
#include "UI/Core/WindowSystem.h"
#include "UI/Dialogs/GenericConfirmDialog.h"
#include "UI/Dialogs/MessageBox.h"
#include "UI/Inventory/InventoryCtrl.h"
#include "UI/Inventory/InventoryExtension.h"
#include "UI/RmlBridge/RmlElementBox.h"
#include "Render/RmlUi/RmlUiRuntime.h"

#include <RmlUi/Core/Element.h>
#include <RmlUi/Core/ElementDocument.h>

#include "json.hpp"

#include <exception>
#include <optional>
#include <string>
#include <string_view>

// `ui` and `slot-pixel`: where the open item windows are, in the window pixels
// `click-ui` takes. Windows are laid out by their themes, so a script asks
// instead of hard-coding pixels.
namespace
{
using App::Control::ErrorCode;
using App::Control::Request;
using mu::ui::window::CInventoryCtrl;
using nlohmann::json;

struct NamedWindow
{
    std::string_view name;
    DWORD key;
};

// The windows `ui` reports when they are open.
constexpr NamedWindow Windows[] = {
    {"inventory", mu::ui::window::INTERFACE_INVENTORY},
    {"inventory_extension", mu::ui::window::INTERFACE_INVENTORY_EXT},
    {"character", mu::ui::window::INTERFACE_CHARACTER},
    {"trade", mu::ui::window::INTERFACE_TRADE},
    {"storage", mu::ui::window::INTERFACE_STORAGE},
    {"storage_extension", mu::ui::window::INTERFACE_STORAGE_EXT},
    {"mix", mu::ui::window::INTERFACE_MIXINVENTORY},
    {"npc_shop", mu::ui::window::INTERFACE_NPCSHOP},
    {"lucky_item", mu::ui::window::INTERFACE_LUCKYITEMWND},
    {"chat_input", mu::ui::window::INTERFACE_CHATINPUTBOX},
    {"party", mu::ui::window::INTERFACE_PARTY},
    {"command", mu::ui::window::INTERFACE_COMMAND},
    {"my_shop", mu::ui::window::INTERFACE_MYSHOP_INVENTORY},
    {"purchase_shop", mu::ui::window::INTERFACE_PURCHASESHOP_INVENTORY},
    {"npc_quest", mu::ui::window::INTERFACE_NPCQUEST},
    {"npc_dialogue", mu::ui::window::INTERFACE_NPC_DIALOGUE},
    {"quest_progress", mu::ui::window::INTERFACE_QUEST_PROGRESS},
    {"quest_progress_etc", mu::ui::window::INTERFACE_QUEST_PROGRESS_ETC},
    {"my_quest", mu::ui::window::INTERFACE_MYQUEST},
    {"friends", mu::ui::window::INTERFACE_FRIEND},
    {"guild_make", mu::ui::window::INTERFACE_NPCGUILDMASTER},
    {"guild_info", mu::ui::window::INTERFACE_GUILDINFO},
    {"cash_shop", mu::ui::window::INTERFACE_INGAMESHOP},
};

json Pixel(float x, float y)
{
    json pixel;
    pixel["x"] = x;
    pixel["y"] = y;
    return pixel;
}

// Adds the element `selector` finds in a window under `name`, with its drawn rectangle in window
// pixels, its transforms included, while it and its window are shown.
void AddElement(json& elements, const std::string& name, Rml::Element* element)
{
    Rml::Vector2f offset;
    Rml::Vector2f size;
    if (element == nullptr || !element->IsVisible(true) ||
        !UI::RmlBridge::DrawnBox(*element, Rml::BoxArea::Border, offset, size))
    {
        return;
    }
    json rect = Pixel(offset.x, offset.y);
    rect["width"] = size.x;
    rect["height"] = size.y;
    elements[name] = std::move(rect);
}

void AddElement(json& elements, const std::string& name, UI::Windows::WindowId window, const std::string& selector)
{
    AddElement(elements, name, UI::Windows::FindElement(window, selector.c_str()));
}

json RoomDocument(Rml::ElementDocument& document, const Rml::String& model, json& elements)
{
    json entry;
    for (const char* name : {"chat_field", "btn_invite", "btn_invite_send", "btn_minimize", "btn_maximize"})
        AddElement(elements, model + "." + name, document.GetElementById(name));
    if (auto* field = document.GetElementById("chat_field"))
    {
        entry["draft"] = field->GetAttribute<Rml::String>("value", "");
        entry["locked"] = field->HasAttribute("disabled");
    }
    entry["lines"] = json::array();
    entry["participants_rml"] = json::array();
    Rml::ElementList pals;
    document.QuerySelectorAll(pals, "#pal_pane .pal");
    for (auto* pal : pals)
        if (!pal->GetInnerRML().empty())
            entry["participants_rml"].push_back(pal->GetInnerRML());
    Rml::ElementList rows;
    document.QuerySelectorAll(rows, "#chat_log .line");
    for (auto* row : rows)
    {
        auto* speaker = row->QuerySelector(".speaker");
        auto* text = row->QuerySelector(".say");
        if (!text || text->GetInnerRML().empty())
            continue;
        entry["lines"].push_back(
            {{"speaker_rml", speaker ? speaker->GetInnerRML() : ""}, {"text_rml", text ? text->GetInnerRML() : ""}});
    }
    return entry;
}

// The social family owns independent documents, including several letters or rooms at once.
// Inspect only the shown documents in the main runtime, without building or focusing any view.
json SocialDocuments(json& elements)
{
    json documents = json::array();
    auto* context = RmlUiRuntime::Instance().GetContext();
    if (context == nullptr || !UI::Windows::IsVisible(mu::ui::window::INTERFACE_FRIEND))
        return documents;
    for (int index = 0; index < context->GetNumDocuments(); ++index)
    {
        auto* document = context->GetDocument(index);
        if (!document || !document->IsVisible())
            continue;
        const auto model = document->GetAttribute<Rml::String>("data-model", "");
        const bool shell = model == "friend_shell";
        const bool write = model.starts_with("letter_write_");
        const bool read = model.starts_with("letter_read_");
        const bool room = model.starts_with("chat_room_");
        if (!shell && !write && !read && !room)
            continue;
        json entry = {{"model", model}, {"kind", shell ? "friends" : write ? "write" : read ? "read" : "room"}};
        const auto add = [&](const char* name, const Rml::String& selector)
        { AddElement(elements, model + "." + name, document->QuerySelector(selector)); };
        add("close", shell || room ? "#btn_close" : "#btn_close_x");
        if (room)
            entry.update(RoomDocument(*document, model, elements));
        if (shell)
        {
            for (const char* action : {"add", "delete_friend", "chat", "write_friend", "write", "read", "delete_mail"})
                add(action, "button[data-event-click=\"shell_action('" + Rml::String(action) + "')\"]");
            for (int tab = 0; tab < 3; ++tab)
                AddElement(elements, model + ".tab." + std::to_string(tab),
                           document->QuerySelector("#tabs button:nth-child(" + std::to_string(tab + 1) + ")"));
            for (const char* pane : {"friends", "mail", "windows"})
            {
                Rml::ElementList rows;
                document->QuerySelectorAll(rows, "#" + Rml::String(pane) + "_pane .row");
                int row = 0;
                for (auto* element : rows)
                {
                    if (element->IsVisible(true))
                        AddElement(elements, model + "." + pane + "." + std::to_string(row++), element);
                }
            }
        }
        if (write)
        {
            add("mailto", "#mailto_field");
            add("subject", "#subject_field");
            add("body", "#body_field");
            add("send", "button[data-event-click=\"letter_action('send')\"]");
        }
        if (read)
        {
            add("delete", "button[data-event-click=\"letter_action('delete')\"]");
            json lines = json::array();
            Rml::ElementList rows;
            document->QuerySelectorAll(rows, "#body_pane .line");
            for (auto* element : rows)
                if (element->IsVisible(true))
                    lines.push_back(element->GetInnerRML());
            entry["lines_rml"] = std::move(lines);
        }
        documents.push_back(std::move(entry));
    }
    return documents;
}

json GuildRows(Rml::Element& panel, const std::string& name, json& elements)
{
    json members = json::array();
    for (const char* group : {".gm-grid .gm-cell", ".gm-palette .gm-cell", ".gi-member-row"})
    {
        Rml::ElementList rows;
        panel.QuerySelectorAll(rows, group);
        int index = 0;
        for (auto* row : rows)
        {
            if (!row->IsVisible(true))
                continue;
            const std::string kind = Rml::String(group).find("palette") != Rml::String::npos ? "palette"
                                     : Rml::String(group).find("grid") != Rml::String::npos  ? "mark"
                                                                                             : "member";
            if (kind == "member")
            {
                auto* member = row->QuerySelector(".cell-member-name");
                if (member == nullptr || member->GetInnerRML().empty())
                    continue;
                auto* role = row->QuerySelector(".cell-member-role");
                members.push_back({{"name", member->GetInnerRML()}, {"role", role ? role->GetInnerRML() : ""}});
            }
            AddElement(elements, name + "." + kind + "." + std::to_string(index++), row);
        }
    }
    return members;
}

// Inspect guild panels without opening, focusing or changing their data models.
json GuildDocument(UI::Windows::WindowId window, const std::string& name, json& elements)
{
    json entry;
    auto* panel = UI::Windows::FindElement(window, "#panel");
    if (panel == nullptr || !panel->IsVisible(true))
        return nullptr;
    for (const char* id :
         {"btn_make", "btn_back", "btn_next", "btn_exit", "frame_corner_close", "name_field", "gi_tab_hit_0",
          "gi_tab_hit_1", "gi_tab_hit_2", "btn_guild_out", "btn_get_position", "btn_free_position", "btn_get_out"})
        AddElement(elements, name + "." + id, panel->QuerySelector("#" + Rml::String(id)));
    for (const char* id : {"info", "result", "gi_name", "gi_hint_title", "gi_hint_1", "gi_hint_2", "gi_hint_3"})
        if (auto* text = panel->QuerySelector("#" + Rml::String(id)); text && text->IsVisible(true))
            entry[id] = text->GetInnerRML();
    entry["members_rml"] = GuildRows(*panel, name, elements);
    return entry;
}

json GuildDocuments(json& elements)
{
    json documents = json::object();
    documents["make"] = GuildDocument(mu::ui::window::INTERFACE_NPCGUILDMASTER, "guild_make", elements);
    documents["info"] = GuildDocument(mu::ui::window::INTERFACE_GUILDINFO, "guild_info", elements);
    return documents;
}

// Visible shop rows and their drawn rectangles, from the actual Rml documents.
json ShopRows(Rml::ElementDocument& document, const std::string& model, const char* selector, const char* group,
              json& elements)
{
    json result = json::array();
    Rml::ElementList rows;
    document.QuerySelectorAll(rows, selector);
    int index = 0;
    for (auto* row : rows)
    {
        const std::string name = model + "." + group + "." + std::to_string(index++);
        if (!row->IsVisible(true))
            continue;
        AddElement(elements, name, row);
        json entry = {{"element", name},
                      {"rml", row->GetInnerRML()},
                      {"disabled", row->IsClassSet("disabled")},
                      {"selected", row->IsClassSet("selected")}};
        if (auto* buy = row->QuerySelector(".igs-buy"))
            AddElement(elements, name + ".buy", buy);
        result.push_back(std::move(entry));
    }
    return result;
}

json ShopDocument(Rml::ElementDocument& document, const Rml::String& model, json& elements)
{
    json entry = {{"model", model}};
    for (const char* id : {"igs_page_prev", "igs_page_next", "igs_storage_prev", "igs_storage_next", "igs_use",
                           "igs_refresh", "igs_close", "igs_gift_id", "igs_gift_message"})
        AddElement(elements, model + "." + id, document.GetElementById(id));
    for (const char* id : {"igs_name", "igs_price", "igs_title", "igs_item_info", "igs_notice"})
        if (auto* text = document.GetElementById(id); text && text->IsVisible(true))
            entry[id] = text->GetInnerRML();
    entry["zones"] = ShopRows(document, model, "#igs_zones .igs-zone", "zone", elements);
    entry["categories"] = ShopRows(document, model, "#igs_categories .igs-category", "category", elements);
    entry["packages"] = ShopRows(document, model, "#igs_packages .igs-package", "package", elements);
    entry["wallet"] = ShopRows(document, model, "#igs_wallet .igs-wallet-row", "wallet", elements);
    entry["tabs"] = ShopRows(document, model, "#igs_storage_tabs .igs-storage-tab", "tab", elements);
    entry["storage"] = ShopRows(document, model, "#igs_storage_list .igs-row", "storage", elements);
    entry["options"] = ShopRows(document, model, "#igs_option_list .igs-option", "option", elements);
    entry["buttons"] = ShopRows(document, model, ".igs-dialog-buttons .igs-btn", "button", elements);
    return entry;
}

// Shop documents are independent modal windows. Inspect only; never focus or edit an input.
json ShopDocuments(json& elements)
{
    json result = json::array();
    auto* context = RmlUiRuntime::Instance().GetContext();
    if (!context)
        return result;
    for (int index = 0; index < context->GetNumDocuments(); ++index)
    {
        auto* document = context->GetDocument(index);
        if (!document || !document->IsVisible())
            continue;
        const auto model = document->GetAttribute<Rml::String>("data-model", "");
        if (model == "in_game_shop" || model.starts_with("igs_"))
            result.push_back(ShopDocument(*document, model, elements));
        auto* panel = document->GetElementById("panel");
        if (panel && panel->IsVisible(true) &&
            panel->GetAttribute<Rml::String>("data-model", "") == "generic_confirm_dialog")
        {
            json dialog = {{"model", "generic_confirm_dialog"}};
            dialog["lines"] = ShopRows(*document, "generic_confirm_dialog", ".gcd-line", "line", elements);
            for (const char* id : {"gcd_btn_primary", "gcd_btn_secondary", "gcd_btn_cancel"})
                AddElement(elements, Rml::String("generic_confirm_dialog.") + id, document->GetElementById(id));
            result.push_back(std::move(dialog));
        }
    }
    return result;
}

// Quest rows are observations of the shown document, not requests or synthetic state.
json QuestRows(Rml::Element& panel, const std::string& model, const char* selector, const char* group,
               json& elements)
{
    json result = json::array();
    Rml::ElementList rows;
    panel.QuerySelectorAll(rows, selector);
    int index = 0;
    for (auto* row : rows)
    {
        const auto name = model + "." + group + "." + std::to_string(index++);
        if (!row->IsVisible(true) || row->GetInnerRML().empty())
            continue;
        AddElement(elements, name, row);
        result.push_back({{"element", name}, {"rml", row->GetInnerRML()},
                          {"selected", row->IsClassSet("selected")},
                          {"unmet", row->IsClassSet("row-requirement-unmet")}});
    }
    return result;
}

json QuestDocument(Rml::Element& panel, const std::string& model, json& elements)
{
    json entry = {{"model", model}};
    for (const char* id : {"btn_prev", "btn_next", "btn_complete", "btn_exit", "frame_corner_close",
                           "btn_npc_prev", "btn_npc_next", "btn_ans_prev", "btn_ans_next", "tab_quest",
                           "tab_jobchange", "tab_castletemple", "btn_quest_open", "btn_quest_giveup"})
    {
        auto* button = panel.QuerySelector("#" + Rml::String(id));
        if (!button || !button->IsVisible(true))
            continue;
        AddElement(elements, model + "." + id, button);
        entry["buttons"][id] = {{"locked", button->IsClassSet("locked")},
                                 {"disabled", button->IsClassSet("disabled")}, {"rml", button->GetInnerRML()}};
    }
    entry["answers"] = QuestRows(panel, model, ".nd-answer-row, .qp-answer-row", "answer", elements);
    entry["quests"] = QuestRows(panel, model, ".quest-row", "quest", elements);
    entry["lines"] = QuestRows(panel, model,
        "#title, .nd-line, .qp-subject, .qp-npc-name, .qp-line, .qp-player-words, .qp-reward-row, "
        ".quest-content-row, .quest-empty-msg span", "line", elements);
    return entry;
}

json QuestDocuments(json& elements)
{
    json result = json::array();
    auto* context = RmlUiRuntime::Instance().GetContext();
    if (!context)
        return result;
    for (int index = 0; index < context->GetNumDocuments(); ++index)
    {
        auto* document = context->GetDocument(index);
        auto* panel = document ? document->GetElementById("panel") : nullptr;
        if (!panel || !panel->IsVisible(true))
            continue;
        const auto model = panel->GetAttribute<Rml::String>("data-model", "");
        if (model == "npc_dialogue" || model == "quest_progress" || model == "quest_progress_etc" ||
            model == "my_quest_info")
            result.push_back(QuestDocument(*panel, model, elements));
    }
    return result;
}

// Read visible modal button geometry, never the contents of password fields.
void AddModalElements(json& elements)
{
    auto* context = RmlUiRuntime::Instance().GetContext();
    if (context == nullptr)
        return;
    for (int index = 0; index < context->GetNumDocuments(); ++index)
    {
        auto* document = context->GetDocument(index);
        if (document == nullptr || !document->IsVisible())
            continue;
        AddElement(elements, "dialog.input", document->GetElementById("gcd_input"));
        auto* stage = document->GetElementById("stage");
        if (stage == nullptr || stage->GetAttribute<Rml::String>("data-model", "") != "message_box_view")
            continue;
        Rml::ElementList buttons;
        stage->QuerySelectorAll(buttons, "#buttons .box-btn");
        int button = 0;
        for (auto* element : buttons)
            if (element->IsVisible(true))
                AddElement(elements, "dialog.button." + std::to_string(button++), element);
    }
}

struct NamedElement
{
    std::string_view name;
    UI::Windows::WindowId window;
    std::string_view selector;
};

// Buttons a scenario presses with `click-ui`, by name: the ids both themes' documents share.
constexpr NamedElement Buttons[] = {
    {"trade.confirm", mu::ui::window::INTERFACE_TRADE, "#my_confirm"},
    {"trade.zen", mu::ui::window::INTERFACE_TRADE, "#btn_zen"},
    {"inventory.repair", mu::ui::window::INTERFACE_INVENTORY, "#btn_repair"},
    {"inventory.my_shop", mu::ui::window::INTERFACE_INVENTORY, "#btn_myshop"},
    {"my_shop.title", mu::ui::window::INTERFACE_MYSHOP_INVENTORY, "#shop_title"},
    {"my_shop.open", mu::ui::window::INTERFACE_MYSHOP_INVENTORY, "#btn_open"},
    {"my_shop.close", mu::ui::window::INTERFACE_MYSHOP_INVENTORY, "#btn_close"},
    {"npc_quest.complete", mu::ui::window::INTERFACE_NPCQUEST, "#btn_complete"},
    {"npc_quest.close", mu::ui::window::INTERFACE_NPCQUEST, "#btn_exit"},
    // The "+" buttons, shown while there are level-up points; command for a Dark Lord only.
    {"character.stat.strength", mu::ui::window::INTERFACE_CHARACTER, "#btn_stat_str"},
    {"character.stat.agility", mu::ui::window::INTERFACE_CHARACTER, "#btn_stat_agi"},
    {"character.stat.vitality", mu::ui::window::INTERFACE_CHARACTER, "#btn_stat_vit"},
    {"character.stat.energy", mu::ui::window::INTERFACE_CHARACTER, "#btn_stat_ene"},
    {"character.stat.command", mu::ui::window::INTERFACE_CHARACTER, "#btn_stat_cmd"},
    {"npc_shop.repair", mu::ui::window::INTERFACE_NPCSHOP, "#btn_repair"},
    {"npc_shop.repair_all", mu::ui::window::INTERFACE_NPCSHOP, "#btn_repair_all"},
};

struct NamedCommand
{
    std::string_view name;
    int command;
};

constexpr NamedCommand Commands[] = {
    {"command.trade", COMMAND_TRADE},
    {"command.purchase", COMMAND_PURCHASE},
    {"command.party", COMMAND_PARTY},
    {"command.guild", COMMAND_GUILD},
};

json Elements()
{
    json elements = json::object();
    for (const NamedElement& button : Buttons)
        AddElement(elements, std::string(button.name), button.window, std::string(button.selector));
    for (const NamedCommand& command : Commands)
    {
        AddElement(elements, std::string(command.name), mu::ui::window::INTERFACE_COMMAND,
                   ".cmd-btn[data-command=\"" + std::to_string(command.command) + "\"]");
    }
    // The quest dialog's answers by their number, which rows without text skip.
    for (int answer = 0; answer < MAX_ANSWER_FOR_DIALOG; ++answer)
    {
        AddElement(elements, "npc_quest.answer." + std::to_string(answer), mu::ui::window::INTERFACE_NPCQUEST,
                   ".nq-answer-row[data-answer=\"" + std::to_string(answer) + "\"]");
    }
    return elements;
}

// The grid control while the window that owns it is open, or nothing.
std::optional<CInventoryCtrl*> OpenGrid(DWORD windowKey, CInventoryCtrl* grid)
{
    if (grid == nullptr || !g_pNewUISystem->IsVisible(windowKey))
    {
        return std::nullopt;
    }
    return grid;
}

// Inventory slot numbers are those `state` reports: the main grid starts after
// the equipment, the extension grids follow it.
[[nodiscard]] bool IsInMainGrid(CInventoryCtrl* main, int slot)
{
    return main != nullptr && slot >= main->GetIndexOffset() &&
           slot < main->GetIndexOffset() + main->GetNumberOfColumn() * main->GetNumberOfRow();
}

[[nodiscard]] bool IsInventorySlot(int slot)
{
    const bool inExtension = slot >= MAX_MY_INVENTORY_INDEX &&
                             slot < MAX_MY_INVENTORY_INDEX + MAX_INVENTORY_EXT_COUNT * MAX_INVENTORY_EXT_ONE;
    return IsInMainGrid(g_pMyInventory->GetInventoryCtrl(), slot) || inExtension;
}

std::optional<CInventoryCtrl*> InventoryGrid(int slot)
{
    CInventoryCtrl* main = g_pMyInventory->GetInventoryCtrl();
    if (IsInMainGrid(main, slot))
    {
        return OpenGrid(mu::ui::window::INTERFACE_INVENTORY, main);
    }
    return OpenGrid(mu::ui::window::INTERFACE_INVENTORY_EXT, g_pMyInventoryExt->TryGetExtensionByInventoryIndex(slot));
}

std::optional<CInventoryCtrl*> NamedGrid(std::string_view name, int slot)
{
    using namespace mu::ui::window;

    if (name == "inventory")
        return InventoryGrid(slot);
    if (name == "trade")
        return OpenGrid(INTERFACE_TRADE, g_pTrade->GetMyInvenCtrl());
    if (name == "trade_partner")
        return OpenGrid(INTERFACE_TRADE, g_pTrade->GetYourInvenCtrl());
    if (name == "storage")
        return OpenGrid(INTERFACE_STORAGE, g_pStorageInventory->GetInventoryCtrl());
    if (name == "mix")
        return OpenGrid(INTERFACE_MIXINVENTORY, g_pMixInventory->GetInventoryCtrl());
    if (name == "npc_shop")
        return OpenGrid(INTERFACE_NPCSHOP, g_pNPCShop->GetInventoryCtrl());
    if (name == "my_shop")
        return OpenGrid(INTERFACE_MYSHOP_INVENTORY, g_pMyShopInventory->GetInventoryCtrl());
    if (name == "purchase_shop")
        return OpenGrid(INTERFACE_PURCHASESHOP_INVENTORY, g_pPurchaseShopInventory->GetInventoryCtrl());
    return std::nullopt;
}

[[nodiscard]] bool IsKnownGrid(std::string_view name)
{
    return name == "inventory" || name == "trade" || name == "trade_partner" || name == "storage" || name == "mix" ||
           name == "npc_shop" || name == "my_shop" || name == "purchase_shop" || name == "equipment";
}

// The middle of a square, from the grid's geometry, which is in window pixels.
std::string SquarePixel(const Request& request, CInventoryCtrl& grid, int slot)
{
    const int localIndex = slot - grid.GetIndexOffset();
    const int columns = grid.GetNumberOfColumn();
    if (localIndex < 0 || localIndex >= columns * grid.GetNumberOfRow())
    {
        return App::Control::EncodeError(request.EncodedId(), ErrorCode::BadRequest, "the grid has no such slot");
    }

    const UI::Items::GridRect square = grid.Geometry().CellsRect(localIndex % columns, localIndex / columns, 1, 1);
    return App::Control::EncodeResult(request.EncodedId(),
                                      Pixel(square.x + square.width / 2.f, square.y + square.height / 2.f).dump());
}

std::string EquipmentPixel(const Request& request, int slot)
{
    if (!g_pNewUISystem->IsVisible(mu::ui::window::INTERFACE_INVENTORY))
    {
        return App::Control::EncodeError(request.EncodedId(), ErrorCode::NotOpen, "the inventory is not open");
    }

    POINT center{};
    if (!g_pMyInventory->GetEquipmentSlotCenter(slot, center))
    {
        return App::Control::EncodeError(request.EncodedId(), ErrorCode::BadRequest, "no such equipment slot");
    }
    return App::Control::EncodeResult(request.EncodedId(),
                                      Pixel(static_cast<float>(center.x), static_cast<float>(center.y)).dump());
}
} // namespace

namespace App::Control::Commands
{
std::string Ui(const Request& request, std::unique_ptr<Act>&)
{
    json windows = json::array();
    for (const NamedWindow& window : Windows)
    {
        if (g_pNewUISystem->IsVisible(window.key))
        {
            windows.push_back(window.name);
        }
    }
    // A dialog waiting for Enter or Esc, e.g. an incoming trade request.
    if (!g_MessageBox->IsEmpty() || mu::ui::window::g_pGenericConfirmDialog->IsVisible())
    {
        windows.push_back("message_box");
    }

    json result;
    result["windows"] = windows;
    result["elements"] = Elements();
    result["social_documents"] = SocialDocuments(result["elements"]);
    result["guild_documents"] = GuildDocuments(result["elements"]);
    result["shop_documents"] = ShopDocuments(result["elements"]);
    result["quest_documents"] = QuestDocuments(result["elements"]);
    AddModalElements(result["elements"]);
    return EncodeResult(request.EncodedId(), result.dump());
}

std::string SlotPixel(const Request& request, std::unique_ptr<Act>&)
{
    std::string grid;
    int slot = -1;
    if (!request.GetString("grid", grid) || !request.GetInt("slot", slot))
    {
        return EncodeError(request.EncodedId(), ErrorCode::BadRequest, "`slot-pixel` needs `grid` and `slot`");
    }
    if (!IsKnownGrid(grid))
    {
        return EncodeError(request.EncodedId(), ErrorCode::BadRequest,
                           "unknown `grid` `" + grid +
                               "`; known: inventory, equipment, trade, trade_partner, storage, mix, npc_shop, my_shop, "
                               "purchase_shop");
    }
    if (grid == "equipment")
    {
        return EquipmentPixel(request, slot);
    }

    if (grid == "inventory" && !IsInventorySlot(slot))
    {
        return EncodeError(request.EncodedId(), ErrorCode::BadRequest,
                           "the inventory has no slot " + std::to_string(slot) + "; equipment is the `equipment` grid");
    }

    const std::optional<CInventoryCtrl*> square = NamedGrid(grid, slot);
    if (!square)
    {
        return EncodeError(request.EncodedId(), ErrorCode::NotOpen, "the window of that grid is not open");
    }
    return SquarePixel(request, **square, slot);
}

std::string Console(const Request& request, std::unique_ptr<Act>& /*act*/)
{
    std::string text;
    if (!request.GetString("text", text) || text.empty() || text.front() != '$')
    {
        return EncodeError(request.EncodedId(), ErrorCode::BadRequest, "`text` is a `$` command, e.g. \"$fps 60\"");
    }
    bool known = false;
    try
    {
        known = g_ConsoleDebug->CheckCommand(Core::Text::FromUtf8(text));
    }
    catch (const std::exception&)
    {
        // A command that parses its arguments with std::stof/substr throws on a missing or
        // malformed one ("$fps" without a number); refuse it instead of ending the client.
        return EncodeError(request.EncodedId(), ErrorCode::BadRequest,
                           "`" + text + "` is missing an argument or has a malformed one");
    }
    if (!known)
    {
        return EncodeError(request.EncodedId(), ErrorCode::BadRequest, "the client has no `$` command `" + text + "`");
    }
    nlohmann::json result;
    result["text"] = text;
    return EncodeResult(request.EncodedId(), result.dump());
}
} // namespace App::Control::Commands
