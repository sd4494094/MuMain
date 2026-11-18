// doctest unit tests for loading the in-game shop's script from the client folder: the shipped
// script loads without a download, a load never deletes it, and a byte order mark picks the
// script's encoding.

#include "App/stdafx.h"

#include <doctest.h>

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <initializer_list>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "GameShop/ShopListManager/ShopListManager.h"

namespace
{
constexpr unsigned short kSaleZone = 512;
constexpr unsigned short kYear = 2012;
constexpr unsigned short kYearId = 84;

// Runs a test in its own empty working directory, like the client in its folder.
class ScopedWorkingDirectory
{
public:
    explicit ScopedWorkingDirectory(const char* name)
        : m_previous(std::filesystem::current_path()), m_directory(std::filesystem::temp_directory_path() / name)
    {
        std::filesystem::remove_all(m_directory);
        std::filesystem::create_directories(m_directory);
        std::filesystem::current_path(m_directory);
    }

    ~ScopedWorkingDirectory()
    {
        std::filesystem::current_path(m_previous);
        std::error_code error;
        std::filesystem::remove_all(m_directory, error);
    }

    ScopedWorkingDirectory(const ScopedWorkingDirectory&) = delete;
    ScopedWorkingDirectory& operator=(const ScopedWorkingDirectory&) = delete;

private:
    std::filesystem::path m_previous;
    std::filesystem::path m_directory;
};

void WriteFiles(const std::filesystem::path& folder, std::initializer_list<const char*> names)
{
    std::filesystem::create_directories(folder);
    for (const char* name : names)
    {
        std::string filename = name;
        std::transform(filename.begin(), filename.end(), filename.begin(),
                       [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
        const char* row = filename.find("category") != std::string::npos ? "1@Test@0@1@0@1@1\n"
                          : filename.find("package") != std::string::npos
                              ? "1@1@98@Test@170@100@Description@Caution@182@184@20120101000000@20991231000000@177@1@"
                                "WCoin@Coin@181@200@1@22@0@0@1@37@0@0@0\n"
                              : "22@Test@Quantity@1@Each@100@37@136@0@1@181@0@0@0@0@0@0\n";
        std::ofstream(folder / name) << row;
    }
}

// The names of the entries in the working directory, as they are spelled on disk.
std::vector<std::string> WorkingDirectoryEntries()
{
    std::vector<std::string> names;
    for (const auto& entry : std::filesystem::directory_iterator(std::filesystem::current_path()))
    {
        names.push_back(entry.path().filename().string());
    }
    return names;
}

void WriteBytes(const std::filesystem::path& file, const std::string& bytes)
{
    std::ofstream(file, std::ios::binary) << bytes;
}

// UTF-16LE bytes of the text, with a byte order mark in front.
std::string Utf16LittleEndianWithMark(std::u16string_view text)
{
    std::string bytes = "\xFF\xFE";
    for (const char16_t unit : text)
    {
        bytes.push_back(static_cast<char>(unit & 0xFF));
        bytes.push_back(static_cast<char>(unit >> 8));
    }
    return bytes;
}

// The number and name of each category the shop list holds, in the script's order.
std::vector<std::pair<int, std::wstring>> LoadedCategories(CShopListManager& manager)
{
    std::vector<std::pair<int, std::wstring>> categories;
    CShopCategoryList* list = manager.GetListPtr()->GetCategoryListPtr();
    CShopCategory category;
    for (int index = 0; list->GetValueByIndex(index, category); ++index)
    {
        categories.emplace_back(category.ProductDisplaySeq, category.CategroyName);
    }
    return categories;
}

WZResult LoadShippedScript(CShopListManager& manager)
{
    CListVersionInfo version{};
    version.Zone = kSaleZone;
    version.year = kYear;
    version.yearId = kYearId;
    // The server address doesn't matter: a found script is never downloaded.
    manager.SetListManagerInfo(HTTP, L"127.0.0.1", L"", L"", L"/remote", L"Data/InGameShopScript", version, 0);
    return manager.LoadScriptList(false);
}
} // namespace

TEST_CASE("the shop loads the shipped script and keeps it [ui][ingameshop]")
{
    const ScopedWorkingDirectory directory("mu_shop_script_shipped");
    const std::filesystem::path folder = "Data/InGameShopScript/512.2012.084";
    WriteFiles(folder, {"IBSCategory.txt", "IBSPackage.txt", "IBSProduct.txt"});

    CShopListManager manager;
    CHECK(LoadShippedScript(manager).IsSuccess());

    CHECK(std::filesystem::exists(folder / "IBSCategory.txt"));
    CHECK(std::filesystem::exists(folder / "IBSPackage.txt"));
    CHECK(std::filesystem::exists(folder / "IBSProduct.txt"));
}

TEST_CASE("the shop loads a script whose folder and files are spelled differently [ui][ingameshop]")
{
    // On a case-sensitive file system the check and the delete found these files, but the open
    // didn't, so every load deleted them.
    const ScopedWorkingDirectory directory("mu_shop_script_spelling");
    const std::filesystem::path folder = "data/ingameshopscript/512.2012.084";
    WriteFiles(folder, {"ibscategory.txt", "ibspackage.txt", "ibsproduct.txt"});

    CShopListManager manager;
    CHECK(LoadShippedScript(manager).IsSuccess());

    CHECK(std::filesystem::exists(folder / "ibscategory.txt"));
    CHECK(std::filesystem::exists(folder / "ibspackage.txt"));
    CHECK(std::filesystem::exists(folder / "ibsproduct.txt"));
    // The folder isn't created a second time in the requested spelling. Listed instead of asking
    // for "Data", which a case-insensitive file system (Windows, macOS) reports for "data" too.
    CHECK(WorkingDirectoryEntries() == std::vector<std::string>{"data"});
}

TEST_CASE("the shop reads a script in each encoding its byte order mark names [ui][ingameshop]")
{
    const ScopedWorkingDirectory directory("mu_shop_script_encodings");
    const std::filesystem::path folder = "Data/InGameShopScript/512.2012.084";
    WriteFiles(folder, {"IBSCategory.txt", "IBSPackage.txt", "IBSProduct.txt"});
    const std::vector<std::pair<int, std::wstring>> expected{{10, L"First"}, {20, L"Second"}};

    SUBCASE("no byte order mark")
    {
        WriteBytes(folder / "IBSCategory.txt", "10@First@0@1@0@1@1\r\n20@Second@0@1@0@2@1\r\n");
        CShopListManager manager;
        REQUIRE(LoadShippedScript(manager).IsSuccess());
        CHECK(LoadedCategories(manager) == expected);
    }
    SUBCASE("UTF-8: the mark is no part of the first row's number")
    {
        WriteBytes(folder / "IBSCategory.txt", "\xEF\xBB\xBF"
                                               "10@First@0@1@0@1@1\r\n20@Second@0@1@0@2@1\r\n");
        CShopListManager manager;
        REQUIRE(LoadShippedScript(manager).IsSuccess());
        CHECK(LoadedCategories(manager) == expected);
    }
    SUBCASE("UTF-16: every row, also after one with a character that holds a 0x0A byte")
    {
        // U+010A is the bytes 0A 01, which a text-mode line reader took for a line break.
        WriteBytes(folder / "IBSCategory.txt",
                   Utf16LittleEndianWithMark(u"10@First\x010A@0@1@0@1@1\r\n20@Second@0@1@0@2@1\r\n"));
        CShopListManager manager;
        REQUIRE(LoadShippedScript(manager).IsSuccess());
        CHECK(LoadedCategories(manager) ==
              std::vector<std::pair<int, std::wstring>>{{10, L"First\x010A"}, {20, L"Second"}});
    }
}

TEST_CASE("the shop refuses an incompatible table without deleting the catalog [ui][ingameshop]")
{
    const ScopedWorkingDirectory directory("mu_shop_script_incompatible");
    const std::filesystem::path folder = "Data/InGameShopScript/512.2012.084";
    WriteFiles(folder, {"IBSCategory.txt", "IBSPackage.txt", "IBSProduct.txt"});
    CShopListManager manager;
    REQUIRE(LoadShippedScript(manager).IsSuccess());

    const char* filename = nullptr;
    std::string bytes;
    SUBCASE("three-field MuEx category")
    {
        filename = "IBSCategory.txt";
        bytes = "0@Test@1119172052\n";
    }
    SUBCASE("four-field MuEx bundle")
    {
        filename = "IBSPackage.txt";
        bytes = "1@01FFFF000000007F0578000000000000270D00000000000000@Test@1119172052\n";
    }
    SUBCASE("fifteen-field MuEx product")
    {
        filename = "IBSProduct.txt";
        bytes = "0@20@0@0@0@1@0@566@Test@600001000002360000E0000000000000000000000000000000@0@1000@1119172052@"
                "Description@0\n";
    }
    SUBCASE("valid category followed by a truncated one")
    {
        filename = "IBSCategory.txt";
        bytes = "1@Test@0@1@0@1@1\n2@Truncated\n";
    }
    SUBCASE("read failure after a valid category")
    {
        constexpr std::size_t OversizedRowBytes = 1100;
        filename = "IBSCategory.txt";
        bytes = "1@Test@0@1@0@1@1\n" + std::string(OversizedRowBytes, '1') + "\n";
    }
    SUBCASE("standard package missing its price sequence list")
    {
        filename = "IBSPackage.txt";
        bytes = "1@1@98@Test@170@100@Description@Caution@182@184@20120101000000@20991231000000@177@1@WCoin@Coin@181@"
                "200@1@22@0@0@1\n";
    }
    SUBCASE("empty product table")
    {
        filename = "IBSProduct.txt";
        bytes = "\n\r\n";
    }
    REQUIRE(filename != nullptr);
    WriteBytes(folder / filename, bytes);
    const auto before = std::filesystem::file_size(folder / filename);
    WZResult result = LoadShippedScript(manager);
    CHECK_FALSE(result.IsSuccess());
    CHECK(result.GetErrorCode() == ERROR_LOAD_SCRIPT);
    const std::string expectedFilename = filename;
    const std::wstring expectedWideFilename(expectedFilename.begin(), expectedFilename.end());
    CHECK(std::wstring(result.GetErrorMessage()).find(expectedWideFilename) != std::wstring::npos);
    CHECK(manager.GetListPtr()->GetCategoryListPtr()->GetSize() == 0);
    CHECK(manager.GetListPtr()->GetPackageListPtr()->GetSize() == 0);
    CHECK(manager.GetListPtr()->GetProductListPtr()->GetSize() == 0);
    for (const char* name : {"IBSCategory.txt", "IBSPackage.txt", "IBSProduct.txt"})
    {
        REQUIRE(std::filesystem::exists(folder / name));
    }
    CHECK(std::filesystem::file_size(folder / filename) == before);
    std::ifstream remaining(folder / filename, std::ios::binary);
    CHECK(std::string(std::istreambuf_iterator<char>(remaining), {}) == bytes);
    remaining.close();

    // A corrected catalog can be retried without restarting or retaining the rejected rows.
    WriteFiles(folder, {"IBSCategory.txt", "IBSPackage.txt", "IBSProduct.txt"});
    CHECK(LoadShippedScript(manager).IsSuccess());
    CHECK(manager.GetListPtr()->GetPackageListPtr()->GetSize() == 1);
    CHECK(manager.GetListPtr()->GetProductListPtr()->GetSize() == 1);
}

TEST_CASE("a package can omit its trailing cash options [ui][ingameshop]")
{
    const ScopedWorkingDirectory directory("mu_shop_script_cash_defaults");
    const std::filesystem::path folder = "Data/InGameShopScript/512.2012.084";
    WriteFiles(folder, {"IBSCategory.txt", "IBSPackage.txt", "IBSProduct.txt"});
    WriteBytes(folder / "IBSPackage.txt", "1@1@98@Test@170@100@Description@Caution@182@184@20120101000000@"
                                          "20991231000000@177@1@WCoin@Coin@181@200@1@22@0@0@1@37\n");
    CShopListManager manager;
    REQUIRE(LoadShippedScript(manager).IsSuccess());
    CShopPackage package;
    REQUIRE(manager.GetListPtr()->GetPackageListPtr()->GetValueByKey(98, package));
    CHECK(package.Price == 100);
    CHECK(package.GetProductCount() == 1);
    CHECK(package.GetPriceCount() == 1);
    CHECK_FALSE(package.DeductMileageFlag);
    CHECK(package.CashType == 0);
    CHECK(package.CashTypeFlag == 0);
}
