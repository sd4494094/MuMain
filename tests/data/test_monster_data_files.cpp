#include "stdafx.h"

#include "doctest.h"

#include "ClientDataScope.h"
#include "TemporaryMonsterFolder.h"

#include "Core/Utilities/Log/MuLogger.h"
#include "Data/DataHandler/MonsterData/MonsterDataHandler.h"
#include "Data/DataHandler/MonsterData/MonsterJsonStorage.h"
#include "Data/DataHandler/TextFile.h"
#include "Data/GameData/MonsterData/LegacyMonsterKind.h"
#include "Data/GameData/MonsterData/MonsterDatabase.h"
#include "Data/GameData/MonsterData/MonsterKind.h"
#include "Data/GameData/MonsterData/MonstersJson.h"

#include <spdlog/sinks/ostream_sink.h>

#include <algorithm>
#include <filesystem>
#include <memory>
#include <sstream>
#include <string>
#include <string_view>
#include <vector>

using Data::Items::HasFatal;
using Data::Items::ItemDataIssue;
using Data::Items::ItemDataIssueSeverity;
using Data::Monsters::MonsterDefinition;

namespace
{
const std::filesystem::path ClientData = MU_TEST_DATA_DIR;

std::string Messages(const std::vector<ItemDataIssue>& issues)
{
    std::string text;
    for (const ItemDataIssue& issue : issues)
    {
        text += issue.ToString() + "\n";
    }
    return text;
}

const MonsterDefinition* FindMonster(const std::vector<MonsterDefinition>& monsters, int number)
{
    const auto found = std::find_if(monsters.begin(), monsters.end(),
                                    [&](const MonsterDefinition& monster) { return monster.number == number; });
    return found == monsters.end() ? nullptr : &*found;
}

// What the "data" log gets while it lives.
class DataLogCapture
{
public:
    DataLogCapture() : m_logger(mu::log::Get("data")), m_sink(std::make_shared<spdlog::sinks::ostream_sink_st>(m_text))
    {
        m_logger->sinks().push_back(m_sink);
    }

    ~DataLogCapture()
    {
        std::vector<spdlog::sink_ptr>& sinks = m_logger->sinks();
        sinks.erase(std::remove(sinks.begin(), sinks.end(), m_sink), sinks.end());
    }

    DataLogCapture(const DataLogCapture&) = delete;
    DataLogCapture& operator=(const DataLogCapture&) = delete;

    // The logged line that holds `part`; empty when none does.
    std::string LineWith(std::string_view part) const
    {
        std::istringstream lines(m_text.str());
        std::string line;
        while (std::getline(lines, line))
        {
            if (line.find(part) != std::string::npos)
            {
                return line;
            }
        }
        return {};
    }

private:
    std::ostringstream m_text;
    std::shared_ptr<spdlog::logger> m_logger;
    spdlog::sink_ptr m_sink;
};
} // namespace

TEST_CASE("Shipped monster list: loads, with only the warning about 252's empty name [data][monsters]")
{
    const Data::Monsters::MonsterDataLoadResult loaded =
        Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");

    REQUIRE_MESSAGE(loaded.issues.size() == 1, Messages(loaded.issues));
    CHECK(loaded.issues[0].severity == ItemDataIssueSeverity::Warning);
    CHECK(loaded.issues[0].number == 252);
    CHECK(loaded.monsters.size() == 565);
}

TEST_CASE("Shipped monster list: written in the writer's format [data][monsters]")
{
    const std::filesystem::path file = ClientData / "Monsters" / "Monsters.json";
    const Data::Monsters::MonsterDataLoadResult loaded = Data::Monsters::LoadMonstersFile(file);
    const auto text = Data::ReadTextFile(file);

    REQUIRE(text.has_value());
    CHECK(Data::Monsters::WriteMonstersJson(loaded.monsters) == *text);
}

TEST_CASE("Shipped monster list: the names the old name file test asked for [data][monsters]")
{
    const Data::Monsters::MonsterDataLoadResult loaded =
        Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");

    // The monsters the game creates on its own (the cinematics, the Elf Soldier, ...).
    for (int number : {42, 297, 318, 464})
    {
        CAPTURE(number);
        const MonsterDefinition* monster = FindMonster(loaded.monsters, number);
        REQUIRE(monster != nullptr);
        CHECK_FALSE(monster->names.GetNeutral().empty());
        CHECK(monster->names.GetTranslations().contains("pt"));
        CHECK(monster->names.GetTranslations().contains("es"));
    }
    CHECK(FindMonster(loaded.monsters, 89)->names.Get("es") == "Esqueleto Mágico");
    CHECK(FindMonster(loaded.monsters, 566)->names.Get("pt") == "Administrador da Guilda Mercenária Tercia");
    CHECK(FindMonster(loaded.monsters, 566)->names.Get("es") == "Tercia de Encargados del Gremio Mercenario");
}

TEST_CASE("Shipped monster list: MuEx ladder monsters have their Chinese display names [data][monsters]")
{
    const auto loaded = Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");
    g_MonsterDatabase.Build(loaded.monsters, "zh-CN");

    CHECK(std::wstring(Data::Monsters::GetMonsterName(25)) == L"冰后");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(38)) == L"魔王巴洛克");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(58)) == L"破坏骑士");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(77)) == L"天魔菲尼斯");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(275)) == L"魔王昆顿");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(309)) == L"丛林召唤者");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(358)) == L"假面巫");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(359)) == L"毒步妖");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(360)) == L"恐惧天使");

    g_MonsterDatabase.SetDisplayLocale("en");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(58)) == L"Tantalos");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(77)) == L"Phoenix of Darkness");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(275)) == L"Kundun");
}

TEST_CASE("Shipped monster list: MuEx names agree with the server's Chinese names [data][monsters]")
{
    const auto loaded = Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");
    g_MonsterDatabase.Build(loaded.monsters, "zh-CN");

    CHECK(std::wstring(Data::Monsters::GetMonsterName(6)) == L"黑巫师");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(8)) == L"毒牛怪");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(12)) == L"毒虫");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(14)) == L"骷髅兵");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(16)) == L"骷髅战士");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(44)) == L"火龙王");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(70)) == L"风后");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(79)) == L"黄金火龙王");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(82)) == L"黄金破坏骑士");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(226)) == L"驯兽师");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(230)) == L"流浪商人阿莱斯");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(231)) == L"武器商人托姆绅");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(235)) == L"圣导士塞维娜");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(241)) == L"战盟使者罗兰斯");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(246)) == L"武器商人苏菲");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(250)) == L"流浪商人海罗德");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(277)) == L"城门1");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(294)) == L"巨斧战士");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(313)) == L"暗黑血狼人");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(406)) == L"弟子黛彬");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(407)) == L"暗黑血狼人扩雷");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(492)) == L"摩斯");
    CHECK(std::wstring(Data::Monsters::GetMonsterName(530)) == L"屠夫");
}

TEST_CASE("Shipped monster list: names are plain text, the Kalima gates too [data][monsters]")
{
    const Data::Monsters::MonsterDataLoadResult loaded =
        Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");

    // The gates' owner text is the UI text MagicStoneOfOwner; a "%" in a name
    // would be a format that nothing fills in.
    for (const MonsterDefinition& monster : loaded.monsters)
    {
        CAPTURE(monster.number);
        CHECK(monster.names.GetNeutral().find('%') == std::string::npos);
        for (const auto& [locale, name] : monster.names.GetTranslations())
        {
            CAPTURE(locale);
            CHECK(name.find('%') == std::string::npos);
        }
    }
    CHECK(FindMonster(loaded.monsters, 152)->names.GetNeutral() == "Gate to Kalima 1");
    CHECK(FindMonster(loaded.monsters, 158)->names.GetNeutral() == "Gate to Kalima 7");
}

TEST_CASE("Shipped monster list: OpenMU's statues 658-668 have its English names and their old kind [data][monsters]")
{
    const Data::Monsters::MonsterDataLoadResult loaded =
        Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");

    CHECK(FindMonster(loaded.monsters, 658)->names.GetNeutral() == "Cursed Statue");
    CHECK(FindMonster(loaded.monsters, 659)->names.GetNeutral() == "Captured Stone Statue (1)");
    CHECK(FindMonster(loaded.monsters, 668)->names.GetNeutral() == "Captured Stone Statue (10)");
    for (int number = 658; number <= 668; ++number)
    {
        CAPTURE(number);
        const MonsterDefinition* monster = FindMonster(loaded.monsters, number);
        REQUIRE(monster != nullptr);
        CHECK(Data::Monsters::ToObjectKind(monster->kind) == Data::Monsters::GetLegacyObjectKind(number));
    }
}

TEST_CASE("Shipped monster list: Tercia and Veina are NPCs [data][monsters]")
{
    // The old rules made them monsters (P7 of the monsters design).
    const Data::Monsters::MonsterDataLoadResult loaded =
        Data::Monsters::LoadMonstersFile(ClientData / "Monsters" / "Monsters.json");

    CHECK(FindMonster(loaded.monsters, 566)->kind == Data::Monsters::MonsterKind::Npc);
    CHECK(FindMonster(loaded.monsters, 567)->kind == Data::Monsters::MonsterKind::Npc);
}

TEST_CASE("Monster data: the game's load fills the table, errors stop it [data][monsters]")
{
    SUBCASE("the shipped file")
    {
        ClientDataScope scope(ClientData.parent_path());
        std::string error;

        CHECK(g_MonsterDataHandler.Load(error));
        CHECK(error.empty());
        CHECK(std::wstring(g_MonsterDatabase.FindDisplayName(2)) == L"Budge Dragon");
    }
    SUBCASE("a broken file")
    {
        TemporaryMonsterFolder folder;
        folder.WriteMonsters(R"({ "formatVersion": 1, "monsters": [ { "number": 7, "name": "X", "kind": "boss" } ] })");
        ClientDataScope scope(folder.Path());
        std::string error;

        CHECK_FALSE(g_MonsterDataHandler.Load(error));
        CHECK(error.find("monster data") != std::string::npos);
    }
    SUBCASE("a missing file")
    {
        TemporaryMonsterFolder folder;
        ClientDataScope scope(folder.Path());
        std::string error;

        CHECK_FALSE(g_MonsterDataHandler.Load(error));
        CHECK(error.find("could not be read") != std::string::npos);
    }
}

TEST_CASE("Monster data: the game's load names the file in the problems it logs [data][monsters]")
{
    TemporaryMonsterFolder folder;
    folder.WriteMonsters(R"({ "formatVersion": 1, "monsters": [
        { "number": 2, "name": {"en": "Budge Dragon", "zz": "Dragon"}, "kind": "monster" } ] })");
    ClientDataScope scope(folder.Path());
    DataLogCapture log;
    std::string error;

    REQUIRE(g_MonsterDataHandler.Load(error));

    // The languages check of the load, like the checks of the file's reader.
    const std::string line = log.LineWith("the zz name is never shown");
    REQUIRE_FALSE(line.empty());
    CHECK(line.find("warning: " + Data::Monsters::GetMonstersFile().generic_string() + ": ") != std::string::npos);
}

TEST_CASE("Monster data: saving writes what loads back, and refuses errors [data][monsters]")
{
    TemporaryMonsterFolder folder;
    const std::filesystem::path file = folder.MonstersFile();
    MonsterDefinition monster;
    monster.number = 2;
    monster.names.Set("en", "Budge Dragon");
    std::vector<MonsterDefinition> monsters = {monster};
    std::vector<ItemDataIssue> issues;

    CHECK(Data::Monsters::SaveMonstersFile(file, monsters, issues));
    CHECK(Data::Monsters::LoadMonstersFile(file).monsters == monsters);

    monsters[0].names.Set("en", "Budge||Dragon");
    issues.clear();
    CHECK_FALSE(Data::Monsters::SaveMonstersFile(file, monsters, issues));
    CHECK(HasFatal(issues));
    CHECK(Data::Monsters::LoadMonstersFile(file).monsters[0].names.GetNeutral() == "Budge Dragon");
    CHECK_FALSE(std::filesystem::exists(file.string() + ".tmp"));
}

TEST_CASE("Monster data: fixtures isolate writes and loads from an external overlay [data][monsters]")
{
    TemporaryMonsterFolder overlay;
    overlay.WriteMonsters(R"({ "formatVersion": 1, "monsters": [
        { "number": 7, "name": "External overlay", "kind": "monster" } ] })");
    const auto original = Data::ReadTextFile(overlay.MonstersFile());
    REQUIRE(original.has_value());
    const std::string overlayPath = overlay.Path().string();
    ScopedDataOverlay external(overlayPath.c_str());
    CHECK(Data::Monsters::GetMonstersFile() == overlay.MonstersFile());

    TemporaryMonsterFolder fixture;
    fixture.WriteMonsters(R"({ "formatVersion": 1, "monsters": [
        { "number": 2, "name": "Fixture monster", "kind": "monster" } ] })");
    {
        ClientDataScope scope(fixture.Path());
        std::string error;
        REQUIRE(g_MonsterDataHandler.Load(error));
        CHECK(std::wstring(g_MonsterDatabase.FindDisplayName(2)) == L"Fixture monster");
        CHECK(g_MonsterDatabase.Find(7) == nullptr);
    }

    CHECK(std::filesystem::is_regular_file(fixture.MonstersFile()));
    CHECK(Data::ReadTextFile(overlay.MonstersFile()) == original);
    CHECK(Data::Monsters::GetMonstersFile() == overlay.MonstersFile());
}

TEST_CASE("Client data scope restores overlay and globals after nesting or a failed constructor [data][monsters]")
{
    const char* value = nullptr;
    SUBCASE("unset") {}
    SUBCASE("empty")
    {
        value = "";
    }
    SUBCASE("path")
    {
        value = "external-overlay";
    }
    ScopedDataOverlay external(value);
    const auto currentOverlay = []() -> std::optional<std::string>
    {
        const char* current = std::getenv("MU_DATA_OVERLAY");
        return current ? std::optional<std::string>(current) : std::nullopt;
    };
    const auto previous = currentOverlay();
    const auto previousDirectory = std::filesystem::current_path();
    ITEM_ATTRIBUTE* const previousItems = ItemAttribute;
    TemporaryMonsterFolder fixture;
    {
        ClientDataScope scope(fixture.Path());
        CHECK_FALSE(currentOverlay().has_value());
        ITEM_ATTRIBUTE* const scopedItems = ItemAttribute;
        {
            ClientDataScope nested(fixture.Path());
        }
        CHECK(ItemAttribute == scopedItems);
        CHECK_FALSE(currentOverlay().has_value());
    }
    CHECK(currentOverlay() == previous);
    CHECK(ItemAttribute == previousItems);
    CHECK(std::filesystem::current_path() == previousDirectory);

    CHECK_THROWS_AS(ClientDataScope(fixture.Path() / "missing"), std::filesystem::filesystem_error);
    CHECK(currentOverlay() == previous);
    CHECK(ItemAttribute == previousItems);
    CHECK(std::filesystem::current_path() == previousDirectory);
}
