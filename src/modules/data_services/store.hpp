#pragma once

#include "platform/data_services.hpp"
#include "platform/db.hpp"
#include "platform/security.hpp"

#include <mutex>

namespace platform::data_services {
inline constexpr std::size_t minimum_password_length = 6;

class Statement {
public:
    Statement(Database& db, std::string sql);
    ~Statement();
    Statement(const Statement&) = delete;
    Statement& operator=(const Statement&) = delete;
    Statement& bind(int index, const std::string& value);
    Statement& bind(int index, std::int64_t value);
    bool step();
    std::string text(int index) const;
    std::int64_t integer(int index) const;

private:
    Database* db_;
    std::string sql_;
    std::vector<DbValue> params_;
    DbRows rows_;
    std::size_t row_ = 0;
    bool executed_ = false;
};

void execute(Database& db, const std::string& sql);

class Transaction {
public:
    explicit Transaction(Database& db);
    ~Transaction();
    void commit();

private:
    Database& db_;
    bool committed_ = false;
};

class Store {
public:
    explicit Store(const AppOptions& options);
    ~Store() = default;
    Store(const Store&) = delete;
    Store& operator=(const Store&) = delete;

    std::int64_t now() const { return clock_(); }
    void audit(const std::string& actor, const security::AuditEvent& event);

    Database db;
    mutable std::recursive_mutex mutex;

private:
    std::function<std::int64_t()> clock_;
};

std::string random_token(const std::string& prefix);
std::string digest(const std::string& text);
std::string password_hash(const std::string& password, const std::string& salt);
std::string text(const Json& object, const std::string& key, std::size_t max = 256);
std::int64_t integer(const Json& object, const std::string& key, std::int64_t min, std::int64_t max);
Json body(const Request& request);
Response json(int status, const Json& value);
security::Scope parse_scope(const Json& value);
Json strings(const std::vector<std::string>& values);
std::vector<std::string> string_list(const Json& value);
void install_identity_routes(App& app, const std::shared_ptr<security::Security>& security);
void install_service_routes(App& app, const std::shared_ptr<security::Security>& security);
void install_gateway_routes(App& app, const std::shared_ptr<Gateway>& gateway);
Handler guarded(const std::shared_ptr<Store>& store, Handler handler);
std::map<std::string, std::string> query_parameters(const std::string& query);
std::int64_t query_number(const std::map<std::string, std::string>& query, const std::string& key,
                          std::int64_t fallback, std::int64_t min, std::int64_t max);
security::Principal load_principal(Store& store, const std::string& user_id);
Json service_json(Statement& row);
}  // namespace platform::data_services
