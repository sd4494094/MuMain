#pragma once

#include <cerrno>
#include <cstdlib>
#include <optional>
#include <string>
#include <system_error>

// Data fixtures must not read or write the developer's overlay. Nested scopes
// restore the preceding value, including an unset variable.
class ScopedDataOverlay
{
public:
    explicit ScopedDataOverlay(const char* value = nullptr) : m_previous(CurrentValue())
    {
        const int error = SetValue(value);
        if (error != 0)
        {
            throw std::system_error(error, std::generic_category(), "setting test data overlay");
        }
    }

    ~ScopedDataOverlay()
    {
        SetValue(m_previous ? m_previous->c_str() : nullptr);
    }

    ScopedDataOverlay(const ScopedDataOverlay&) = delete;
    ScopedDataOverlay& operator=(const ScopedDataOverlay&) = delete;

private:
    static std::optional<std::string> CurrentValue()
    {
        const char* value = std::getenv("MU_DATA_OVERLAY");
        return value ? std::optional<std::string>(value) : std::nullopt;
    }

    static int SetValue(const char* value)
    {
#ifdef _WIN32
        return _putenv_s("MU_DATA_OVERLAY", value ? value : "");
#else
        return (value ? setenv("MU_DATA_OVERLAY", value, 1) : unsetenv("MU_DATA_OVERLAY")) == 0 ? 0 : errno;
#endif
    }

    std::optional<std::string> m_previous;
};
