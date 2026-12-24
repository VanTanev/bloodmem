#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "sqlite3.h"

/*
 * Narrow C shim for BloodMem's SQLite FTS5 cache.
 *
 * Keeps raw sqlite3* / sqlite3_stmt* pointers, NUL-terminated C strings, and
 * SQLITE_TRANSIENT lifetimes on the C side so Blood never needs std.Unsafe.
 * Every handle returned to Blood is a non-zero uintptr_t cast to uint64_t and
 * wrapped in a linear Blood struct that consumes it on close/finalize.
 */

static char *bm_dup_nul(const uint8_t *ptr, size_t len) {
    char *buf = (char *)malloc(len + 1);
    if (!buf) {
        return NULL;
    }
    if (len > 0 && ptr) {
        memcpy(buf, ptr, len);
    }
    buf[len] = '\0';
    return buf;
}

int32_t bm_sqlite_open(const uint8_t *path, size_t path_len, uint64_t *out_db) {
    if (!out_db) {
        return SQLITE_MISUSE;
    }
    *out_db = 0;
    char *zpath = bm_dup_nul(path, path_len);
    if (!zpath) {
        return SQLITE_NOMEM;
    }
    sqlite3 *db = NULL;
    int rc = sqlite3_open_v2(
        zpath,
        &db,
        SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE,
        NULL
    );
    free(zpath);
    if (rc != SQLITE_OK) {
        if (db) {
            sqlite3_close(db);
        }
        return rc;
    }
    sqlite3_busy_timeout(db, 2000);
    *out_db = (uint64_t)(uintptr_t)db;
    return SQLITE_OK;
}

int32_t bm_sqlite_close(uint64_t db_raw) {
    if (db_raw == 0) {
        return SQLITE_OK;
    }
    sqlite3 *db = (sqlite3 *)(uintptr_t)db_raw;
    return sqlite3_close_v2(db);
}

int32_t bm_sqlite_exec(uint64_t db_raw, const uint8_t *sql, size_t sql_len) {
    if (db_raw == 0) {
        return SQLITE_MISUSE;
    }
    char *zsql = bm_dup_nul(sql, sql_len);
    if (!zsql) {
        return SQLITE_NOMEM;
    }
    sqlite3 *db = (sqlite3 *)(uintptr_t)db_raw;
    int rc = sqlite3_exec(db, zsql, NULL, NULL, NULL);
    free(zsql);
    return rc;
}

int32_t bm_sqlite_prepare(
    uint64_t db_raw,
    const uint8_t *sql,
    size_t sql_len,
    uint64_t *out_stmt
) {
    if (db_raw == 0 || !out_stmt) {
        return SQLITE_MISUSE;
    }
    if (sql_len > (size_t)INT_MAX) {
        return SQLITE_TOOBIG;
    }
    *out_stmt = 0;
    sqlite3 *db = (sqlite3 *)(uintptr_t)db_raw;
    sqlite3_stmt *stmt = NULL;
    int rc = sqlite3_prepare_v2(db, (const char *)sql, (int)sql_len, &stmt, NULL);
    if (rc != SQLITE_OK) {
        if (stmt) {
            sqlite3_finalize(stmt);
        }
        return rc;
    }
    *out_stmt = (uint64_t)(uintptr_t)stmt;
    return SQLITE_OK;
}

int32_t bm_sqlite_finalize(uint64_t stmt_raw) {
    if (stmt_raw == 0) {
        return SQLITE_OK;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    return sqlite3_finalize(stmt);
}

int32_t bm_sqlite_step(uint64_t stmt_raw) {
    if (stmt_raw == 0) {
        return SQLITE_MISUSE;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    return sqlite3_step(stmt);
}

int32_t bm_sqlite_reset(uint64_t stmt_raw) {
    if (stmt_raw == 0) {
        return SQLITE_MISUSE;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    int rc = sqlite3_reset(stmt);
    sqlite3_clear_bindings(stmt);
    return rc;
}

int32_t bm_sqlite_bind_int64(uint64_t stmt_raw, int32_t idx, int64_t val) {
    if (stmt_raw == 0) {
        return SQLITE_MISUSE;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    return sqlite3_bind_int64(stmt, idx, (sqlite3_int64)val);
}

int32_t bm_sqlite_bind_text(
    uint64_t stmt_raw,
    int32_t idx,
    const uint8_t *ptr,
    size_t len
) {
    if (stmt_raw == 0) {
        return SQLITE_MISUSE;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    const char *s = ptr ? (const char *)ptr : "";
    return sqlite3_bind_text64(stmt, idx, s, (sqlite3_uint64)len, SQLITE_TRANSIENT, SQLITE_UTF8);
}

int32_t bm_sqlite_bind_blob(
    uint64_t stmt_raw,
    int32_t idx,
    const uint8_t *ptr,
    size_t len
) {
    if (stmt_raw == 0) {
        return SQLITE_MISUSE;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    const void *p = ptr ? (const void *)ptr : (const void *)"";
    return sqlite3_bind_blob64(stmt, idx, p, (sqlite3_uint64)len, SQLITE_TRANSIENT);
}

int32_t bm_sqlite_col_type(uint64_t stmt_raw, int32_t col) {
    if (stmt_raw == 0) {
        return SQLITE_NULL;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    return sqlite3_column_type(stmt, col);
}

int64_t bm_sqlite_col_int64(uint64_t stmt_raw, int32_t col) {
    if (stmt_raw == 0) {
        return 0;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    return (int64_t)sqlite3_column_int64(stmt, col);
}

double bm_sqlite_col_double(uint64_t stmt_raw, int32_t col) {
    if (stmt_raw == 0) {
        return 0.0;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    return sqlite3_column_double(stmt, col);
}

uint64_t bm_sqlite_col_bytes(uint64_t stmt_raw, int32_t col) {
    if (stmt_raw == 0) {
        return 0;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    int n = sqlite3_column_bytes(stmt, col);
    return n > 0 ? (uint64_t)n : 0;
}

uint64_t bm_sqlite_col_blob_copy(
    uint64_t stmt_raw,
    int32_t col,
    uint8_t *dst,
    size_t dst_len
) {
    if (stmt_raw == 0 || !dst || dst_len == 0) {
        return 0;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    const void *src = sqlite3_column_blob(stmt, col);
    int n = sqlite3_column_bytes(stmt, col);
    if (!src || n <= 0) {
        return 0;
    }
    size_t take = (size_t)n < dst_len ? (size_t)n : dst_len;
    memcpy(dst, src, take);
    return (uint64_t)take;
}

uint64_t bm_sqlite_col_text_copy(
    uint64_t stmt_raw,
    int32_t col,
    uint8_t *dst,
    size_t dst_len
) {
    if (stmt_raw == 0 || !dst || dst_len == 0) {
        return 0;
    }
    sqlite3_stmt *stmt = (sqlite3_stmt *)(uintptr_t)stmt_raw;
    const unsigned char *src = sqlite3_column_text(stmt, col);
    int n = sqlite3_column_bytes(stmt, col);
    if (!src || n <= 0) {
        return 0;
    }
    size_t take = (size_t)n < dst_len ? (size_t)n : dst_len;
    memcpy(dst, src, take);
    return (uint64_t)take;
}

uint64_t bm_sqlite_errmsg_copy(uint64_t db_raw, uint8_t *dst, size_t dst_len) {
    if (db_raw == 0 || !dst || dst_len == 0) {
        return 0;
    }
    sqlite3 *db = (sqlite3 *)(uintptr_t)db_raw;
    const char *msg = sqlite3_errmsg(db);
    if (!msg) {
        return 0;
    }
    size_t n = strlen(msg);
    size_t take = n < dst_len ? n : dst_len;
    memcpy(dst, msg, take);
    return (uint64_t)take;
}
