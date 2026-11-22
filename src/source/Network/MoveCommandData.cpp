
#include "stdafx.h"
#include "MoveCommandData.h"
#include "Data/DataHandler/DataFileIO.h"
#include "Core/Utilities/FileHandle.h"

using namespace SEASON3B;
using namespace mu::ui::window;

#pragma pack(push, 1)
typedef struct
{
    int index;
    char szMainMapName[32];
    char szSubMapName[32];
    int iReqLevel;
    int m_iReqMaxLevel;
    int iReqZen;
    int iGateNum;
} MOVEREQINFO_FILE;
#pragma pack(pop)

CMoveCommandData::CMoveCommandData() {}

CMoveCommandData::~CMoveCommandData()
{
    Release();
}

CMoveCommandData* CMoveCommandData::GetInstance()
{
    static CMoveCommandData s_Instance;
    return &s_Instance;
}

bool CMoveCommandData::Create(const std::wstring& filename)
{
    Core::Utilities::FileHandle fp(_wfopen(filename.c_str(), L"rb"));
    if (!fp)
        return false;

    int count = 0;
    if (!DataFileIO::ReadExact(fp.get(), &count, sizeof(int)))
    {
        return false;
    }

    for (int i = 0; i < count; i++)
    {
        MOVEREQINFO_FILE moveReqInfo{};
        if (!DataFileIO::ReadExact(fp.get(), &moveReqInfo, sizeof moveReqInfo))
        {
            return false;
        }
        // Value-initialised: the flags stay false until the move window sets them.
        auto* pMoveInfoData = new MOVEINFODATA{};

        // cppcheck-suppress dangerousTypeCast
        BuxConvert((BYTE*)&moveReqInfo, sizeof moveReqInfo);
        pMoveInfoData->_ReqInfo.index = moveReqInfo.index;
        pMoveInfoData->_ReqInfo.iGateNum = moveReqInfo.iGateNum;
        pMoveInfoData->_ReqInfo.iReqLevel = moveReqInfo.iReqLevel;
        pMoveInfoData->_ReqInfo.iReqZen = moveReqInfo.iReqZen;
        pMoveInfoData->_ReqInfo.m_iReqMaxLevel = moveReqInfo.m_iReqMaxLevel;
        CMultiLanguage::ConvertFromUtf8(pMoveInfoData->_ReqInfo.szMainMapName, moveReqInfo.szMainMapName,
                                        sizeof moveReqInfo.szMainMapName);
        CMultiLanguage::ConvertFromUtf8(pMoveInfoData->_ReqInfo.szSubMapName, moveReqInfo.szSubMapName,
                                        sizeof moveReqInfo.szSubMapName);

        m_listMoveInfoData.push_back(pMoveInfoData);
    }

    return true;
}

void CMoveCommandData::LoadSimplifiedChineseNames()
{
    Core::Utilities::FileHandle file(_wfopen(L"Data\\Local\\Chs\\MoveReq_chs.bmd", L"rb"));
    int count = 0;
    if (!file || !DataFileIO::ReadExact(file.get(), &count, sizeof(count)) || count <= 0 || count > MAX_GATES)
    {
        return;
    }

    decltype(m_simplifiedChineseNames) names;
    for (int index = 0; index < count; ++index)
    {
        MOVEREQINFO_FILE row{};
        if (!DataFileIO::ReadExact(file.get(), &row, sizeof(row)))
        {
            return;
        }

        BuxConvert(reinterpret_cast<BYTE*>(&row), sizeof(row));
        wchar_t name[32]{};
        CMultiLanguage::ConvertFromUtf8(name, row.szMainMapName, sizeof(row.szMainMapName));
        if (name[0] == L'\0' || !names.try_emplace({row.index, row.iGateNum}, name).second)
        {
            return;
        }
    }

    m_simplifiedChineseNames = std::move(names);
}

void CMoveCommandData::Release()
{
    auto li = m_listMoveInfoData.begin();
    for (; li != m_listMoveInfoData.end(); li++)
        delete (*li);
    m_listMoveInfoData.clear();
    m_simplifiedChineseNames.clear();
}

bool CMoveCommandData::OpenMoveReqScript(const std::wstring& filename)
{
    auto& data = *GetInstance();
    if (!data.Create(filename))
    {
        return false;
    }

    data.LoadSimplifiedChineseNames();
    return true;
}

int CMoveCommandData::GetNumMoveMap()
{
    if (m_listMoveInfoData.size() > 0)
        return m_listMoveInfoData.size();

    return -1;
}

const CMoveCommandData::MOVEINFODATA* CMoveCommandData::GetMoveCommandDataByIndex(int iIndex)
{
    auto li = m_listMoveInfoData.begin();
    for (; li != m_listMoveInfoData.end(); li++)
    {
        if ((*li)->_ReqInfo.index == iIndex)
        {
            return (*li);
        }
    }
    return 0;
}

const std::list<CMoveCommandData::MOVEINFODATA*>& CMoveCommandData::GetMoveCommandDatalist()
{
    return m_listMoveInfoData;
}

const wchar_t* CMoveCommandData::GetDisplayMapName(const MOVEREQINFO& route, std::string_view locale) const
{
    if (locale == "zh-CN")
    {
        const auto name = m_simplifiedChineseNames.find({route.index, route.iGateNum});
        if (name != m_simplifiedChineseNames.end())
        {
            return name->second.c_str();
        }
    }

    return route.szMainMapName;
}
