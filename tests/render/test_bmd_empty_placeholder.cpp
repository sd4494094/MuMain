#include "App/stdafx.h"

#include <doctest.h>

#include "Render/Models/BmdFileHeader.h"
#include "Render/Models/ZzzBMD.h"

#include <array>
#include <filesystem>
#include <fstream>
#include <memory>
#include <random>
#include <vector>

namespace
{
constexpr std::size_t EmptyFileBytes = 42;

std::array<std::uint8_t, EmptyFileBytes> EmptyFile()
{
    std::array<std::uint8_t, EmptyFileBytes> bytes{};
    bytes[0] = 'B';
    bytes[1] = 'M';
    bytes[2] = 'D';
    return bytes;
}

class ModelDirectory
{
public:
    ModelDirectory()
        : path(std::filesystem::temp_directory_path() / ("bmd_empty_" + std::to_string(std::random_device{}())))
    {
        REQUIRE(std::filesystem::create_directory(path));
    }
    ~ModelDirectory()
    {
        std::error_code error;
        std::filesystem::remove_all(path, error);
    }
    void Write(std::span<const std::uint8_t> bytes)
    {
        std::ofstream out(path / "Object25.bmd", std::ios::binary | std::ios::trunc);
        out.write(reinterpret_cast<const char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
        REQUIRE(out.good());
    }
    std::wstring Folder() const
    {
        return path.wstring() + L"/";
    }
    std::filesystem::path path;
};
} // namespace

TEST_CASE("Only the exact empty BMD carrier is a placeholder [render][bmd_empty]")
{
    auto bytes = EmptyFile();
    REQUIRE(Render::Models::IsEmptyBmdPlaceholder(bytes));
    for (std::size_t index = 0; index < bytes.size(); ++index)
    {
        CAPTURE(index);
        auto changed = bytes;
        changed[index] ^= 1;
        CHECK_FALSE(Render::Models::IsEmptyBmdPlaceholder(changed));
    }
    for (std::size_t size = 0; size < bytes.size(); ++size)
    {
        CAPTURE(size);
        CHECK_FALSE(Render::Models::IsEmptyBmdPlaceholder(std::span(bytes).first(size)));
    }
    std::vector<std::uint8_t> extended(bytes.begin(), bytes.end());
    extended.push_back(0);
    CHECK_FALSE(Render::Models::IsEmptyBmdPlaceholder(extended));
}

TEST_CASE("Open2 loads and releases empty placeholders without geometry [render][bmd_empty]")
{
    ModelDirectory directory;
    const auto bytes = EmptyFile();
    directory.Write(bytes);
    auto model = std::make_unique<BMD>();
    REQUIRE(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
    CHECK(model->Version == 0);
    CHECK(model->NumMeshs == 0);
    CHECK(model->NumBones == 0);
    CHECK(model->NumActions == 0);
    REQUIRE(model->m_bCompletedAlloc);
    REQUIRE(model->Meshs != nullptr);
    REQUIRE(model->Actions != nullptr);
    CHECK(model->Name[0] == '\0');
    // Existing allocation caching and explicit reload must both retain the empty state.
    auto* meshes = model->Meshs;
    CHECK(model->Open2(directory.Folder().c_str(), L"Object25.bmd", false));
    CHECK(model->Meshs == meshes);
    CHECK(model->Open2(directory.Folder().c_str(), L"Object25.bmd", true));
    model->Release();
    CHECK_FALSE(model->m_bCompletedAlloc);
    CHECK(model->Meshs == nullptr);
    CHECK(model->Actions == nullptr);
    CHECK(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
}

TEST_CASE("Open2 refuses missing and malformed zero-version carriers [render][bmd_empty]")
{
    ModelDirectory directory;
    auto model = std::make_unique<BMD>();
    CHECK_FALSE(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
    const auto empty = EmptyFile();
    for (const std::size_t index : {std::size_t(0), std::size_t(3), std::size_t(4), std::size_t(36), std::size_t(41)})
    {
        CAPTURE(index);
        auto changed = empty;
        changed[index] = 1;
        directory.Write(changed);
        CHECK_FALSE(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
        CHECK_FALSE(model->m_bCompletedAlloc);
        CHECK(model->Meshs == nullptr);
    }
    directory.Write(std::span(empty).first(41));
    CHECK_FALSE(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
    std::vector<std::uint8_t> extra(empty.begin(), empty.end());
    extra.push_back(0);
    directory.Write(extra);
    CHECK_FALSE(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
    directory.Write(empty);
    CHECK(model->Open2(directory.Folder().c_str(), L"Object25.bmd"));
}
