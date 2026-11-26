//************************************************************************
//
// Decompiled by @myheart, @synth3r
// <https://forum.ragezone.com/members/2000236254.html>
//
//
// FILE: ShopList.cpp
//
//

#include "stdafx.h"
#ifdef KJH_ADD_INGAMESHOP_UI_SYSTEM
#include "ShopList.h"

#include <climits>
#include <filesystem>
#include <fstream>
#include <vector>

namespace
{
constexpr wchar_t ByteOrderMark = 0xFEFF;
constexpr int ScriptOpenRetries = 10;
constexpr DWORD ScriptOpenRetryDelayMs = 100;

// A UTF-16 script is read as bytes: a text-mode stream splits lines at any 0x0A byte, which is half of a UTF-16
// line break, and Windows' text mode also changes the bytes of some characters.
std::ios::openmode ScriptOpenMode(FILE_ENCODE encode)
{
    return encode == FE_UNICODE ? std::ifstream::in | std::ifstream::binary : std::ifstream::in;
}
WZResult ScriptLoadError(const wchar_t* path, const wchar_t* reason, std::size_t lineNumber = 0, DWORD systemError = 0)
{
    WZResult result;
    result.SetResult(ERROR_LOAD_SCRIPT, systemError, L"%ls: %ls (line %zu)", reason, path, lineNumber);
    return result;
}
} // namespace

CShopList::CShopList() // OK
{
    this->m_CategoryListPtr = new CShopCategoryList;
    this->m_PackageListPtr = new CShopPackageList;
    this->m_ProductListPtr = new CShopProductList;
}

CShopList::~CShopList() // OK
{
    SAFE_DELETE(m_CategoryListPtr);
    SAFE_DELETE(m_PackageListPtr);
    SAFE_DELETE(m_ProductListPtr);
}

void CShopList::Clear()
{
    m_CategoryListPtr->Clear();
    m_PackageListPtr->Clear();
    m_ProductListPtr->Clear();
}

template <typename Row>
WZResult CShopList::ReadRows(const wchar_t* path, bool (Row::*parse)(std::wstring), std::vector<Row>& rows)
{
    const FILE_ENCODE encoding = IsFileEncodingUtf8(path);
    std::ifstream stream(mu_resolved_narrow_path(path), ScriptOpenMode(encoding));
    for (int retry = 0; !stream.is_open() && retry < ScriptOpenRetries; ++retry)
    {
        Sleep(ScriptOpenRetryDelayMs);
        stream.clear();
        stream.open(mu_resolved_narrow_path(path), ScriptOpenMode(encoding));
    }
    if (!stream.is_open())
        return ScriptLoadError(path, L"Shop script open failed", 0, GetLastError());

    std::size_t lineNumber = 0;
    std::wstring line;
    while (ReadLine(stream, encoding, line))
    {
        ++lineNumber;
        if (line.find_first_not_of(L" \t\r\n") == std::wstring::npos)
            continue;
        Row row;
        if (!(row.*parse)(line))
            return ScriptLoadError(path, L"Invalid shop script row", lineNumber);
        rows.push_back(row);
    }
    if (stream.bad() || !stream.eof())
        return ScriptLoadError(path, L"Shop script read failed", lineNumber + 1);
    if (rows.empty())
        return ScriptLoadError(path, L"Shop script has no rows");
    return WZResult::BuildSuccessResult();
}

WZResult CShopList::LoadCategroy(const wchar_t* szFilePath)
{
    m_CategoryListPtr->Clear();
    std::vector<CShopCategory> rows;
    WZResult result = ReadRows(szFilePath, &CShopCategory::SetCategory, rows);
    if (!result.IsSuccess())
        return result;
    for (const auto& row : rows)
        m_CategoryListPtr->Append(row);
    return result;
}

WZResult CShopList::LoadPackage(const wchar_t* szFilePath)
{
    m_PackageListPtr->Clear();
    std::vector<CShopPackage> rows;
    WZResult result = ReadRows(szFilePath, &CShopPackage::SetPackage, rows);
    if (!result.IsSuccess())
        return result;
    for (const auto& row : rows)
    {
        m_PackageListPtr->Append(row);
        m_CategoryListPtr->InsertPackage(row.ProductDisplaySeq, row.PackageProductSeq);
    }
    return result;
}

WZResult CShopList::LoadProduct(const wchar_t* szFilePath)
{
    m_ProductListPtr->Clear();
    std::vector<CShopProduct> rows;
    WZResult result = ReadRows(szFilePath, &CShopProduct::SetProduct, rows);
    if (!result.IsSuccess())
        return result;
    for (const auto& row : rows)
        m_ProductListPtr->Append(row);
    return result;
}

void CShopList::SetCategoryListPtr(CShopCategoryList* CategoryListPtr) // OK
{
    m_CategoryListPtr = CategoryListPtr;
}

void CShopList::SetPackageListPtr(CShopPackageList* PackagePtr) // OK
{
    m_PackageListPtr = PackagePtr;
}

void CShopList::SetProductListPtr(CShopProductList* ProductListPtr) // OK
{
    m_ProductListPtr = ProductListPtr;
}

FILE_ENCODE CShopList::IsFileEncodingUtf8(const wchar_t* szFilePath) // OK
{
    // The byte order mark is read as bytes, before any text-mode translation.
    std::ifstream ifs(mu_resolved_narrow_path(szFilePath), std::ifstream::in | std::ifstream::binary);
    if (!ifs.is_open())
    {
        return FE_ANSI;
    }

    unsigned char bytes[3] = {};
    ifs.read(reinterpret_cast<char*>(bytes), sizeof(bytes));
    const std::streamsize count = ifs.gcount();

    if (count >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF)
    {
        return FE_UTF8;
    }

    if (count >= 2 && bytes[0] == 0xFF && bytes[1] == 0xFE)
    {
        return FE_UNICODE;
    }

    return FE_ANSI;
}

bool CShopList::ReadLine(std::istream& stream, FILE_ENCODE encode, std::wstring& line)
{
    if (encode == FE_UNICODE)
    {
        // UTF-16LE: two bytes per code unit, the line ends at the code unit 0x000A.
        std::string bytes;
        char unit[2] = {};
        while (stream.read(unit, sizeof(unit)) && !(unit[0] == '\n' && unit[1] == '\0'))
        {
            bytes.append(unit, sizeof(unit));
        }
        if (bytes.empty() && !stream)
        {
            return false;
        }
        if (bytes.size() >= 2 && bytes[bytes.size() - 2] == '\r' && bytes.back() == '\0')
        {
            bytes.resize(bytes.size() - 2);
        }
        bytes.append(2, '\0');
        line = this->GetDecodedString(bytes.data(), encode);
    }
    else
    {
        char buff[1024] = {0};
        if (!stream.getline(buff, sizeof(buff)))
        {
            return false;
        }
        line = this->GetDecodedString(buff, encode);
    }

    // The byte order mark opens the first line; it is no part of the row.
    if (!line.empty() && line.front() == ByteOrderMark)
    {
        line.erase(0, 1);
    }
    return true;
}

std::wstring CShopList::GetDecodedString(const char* buffer, FILE_ENCODE encode) // OK
{
    std::wstring result;

    if (encode == FE_UNICODE)
    {
        const auto* bytes = reinterpret_cast<const unsigned char*>(buffer);
        for (std::size_t index = 0; bytes[index] != 0 || bytes[index + 1] != 0; index += 2)
        {
            const std::uint16_t codeUnit =
                static_cast<std::uint16_t>(bytes[index]) | (static_cast<std::uint16_t>(bytes[index + 1]) << 8);
#if WCHAR_MAX > 0xFFFF
            if (codeUnit >= 0xD800 && codeUnit <= 0xDBFF)
            {
                const std::uint16_t low =
                    static_cast<std::uint16_t>(bytes[index + 2]) | (static_cast<std::uint16_t>(bytes[index + 3]) << 8);
                if (low >= 0xDC00 && low <= 0xDFFF)
                {
                    result.push_back(static_cast<wchar_t>(0x10000 + ((codeUnit - 0xD800) << 10) + (low - 0xDC00)));
                    index += 2;
                    continue;
                }
            }
#endif
            result.push_back(static_cast<wchar_t>(codeUnit));
        }
        return result;
    }

    // FE_ANSI -> CP_ACP, FE_UTF8 -> CP_UTF8. Convert the narrow bytes to UTF-16
    // properly. The old decompiled code reinterpret-cast the narrow ASCII bytes
    // as wchar_t* ("todo: check if that's correct"), which turned a row like
    // "10@Item@200@..." into a single garbage token with no wide '@'
    // delimiters. CStringToken then yielded 1 field instead of 7, so every row
    // decoded to Root=0 -> zero category zones -> no tabs and an empty grid.
    const UINT codePage = (encode == FE_UTF8) ? CP_UTF8 : CP_ACP;

    int cchWideChar = MultiByteToWideChar(codePage, 0, buffer, -1, 0, 0);
    if (cchWideChar <= 0)
    {
        return result; // empty string on conversion failure
    }

    std::vector<wchar_t> wide(static_cast<std::size_t>(cchWideChar));
    if (MultiByteToWideChar(codePage, 0, buffer, -1, wide.data(), cchWideChar) > 0)
        result = wide.data();

    return result;
}
#endif
