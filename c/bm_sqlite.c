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

int32_t bm_sqlite_set_busy_timeout(uint64_t db_raw, int32_t ms) {
    if (db_raw == 0) {
        return SQLITE_MISUSE;
    }
    return sqlite3_busy_timeout((sqlite3 *)(uintptr_t)db_raw, ms);
}

/*
 * The "bm-overlay" VFS: a writable database over a file that never changes.
 *
 * Unwritten pages come from the file, written pages live in memory until close. The file is
 * opened read-only, so this works on a read-only store and beside a writer that holds RESERVED.
 * The file's SHARED lock, once taken, is kept until close: no other process can change the pages
 * below the overlay. The connection must use journal_mode=MEMORY, because xOpen refuses journal
 * files. That refusal also makes a hot journal (a writer died mid-commit, so the file may be torn)
 * fail the first read with SQLITE_CANTOPEN.
 */
typedef struct {
    sqlite3_file base;
    sqlite3_file *file; /* the real file, stored right after this struct */
    uint8_t **pages;    /* written pages by page index; NULL: read the file */
    sqlite3_int64 page_slots;
    sqlite3_int64 end; /* end of the last written page */
    int page_size;     /* 0 until the first write */
} bm_overlay;

static int bm_overlay_close(sqlite3_file *f) {
    bm_overlay *o = (bm_overlay *)f;
    for (sqlite3_int64 i = 0; i < o->page_slots; i++) {
        sqlite3_free(o->pages[i]);
    }
    sqlite3_free(o->pages);
    return o->file->pMethods->xClose(o->file);
}

static int bm_overlay_read(sqlite3_file *f, void *dst, int len, sqlite3_int64 at) {
    bm_overlay *o = (bm_overlay *)f;
    if (o->page_size > 0) {
        /* SQLite reads one page, or a part of page 1. */
        sqlite3_int64 page = at / o->page_size;
        int offset = (int)(at % o->page_size);
        if (offset + len > o->page_size) {
            return SQLITE_IOERR_READ;
        }
        if (page < o->page_slots && o->pages[page]) {
            memcpy(dst, o->pages[page] + offset, (size_t)len);
            return SQLITE_OK;
        }
    }
    return o->file->pMethods->xRead(o->file, dst, len, at);
}

static int bm_overlay_write(sqlite3_file *f, const void *src, int len, sqlite3_int64 at) {
    bm_overlay *o = (bm_overlay *)f;
    if (o->page_size == 0) {
        o->page_size = len;
    }
    if (len != o->page_size || at % len != 0) {
        return SQLITE_IOERR_WRITE;
    }
    sqlite3_int64 page = at / len;
    if (page >= o->page_slots) {
        sqlite3_int64 slots = page + page / 2 + 64;
        uint8_t **grown = sqlite3_realloc64(o->pages, (sqlite3_uint64)slots * sizeof(*grown));
        if (!grown) {
            return SQLITE_IOERR_NOMEM;
        }
        memset(grown + o->page_slots, 0, (size_t)(slots - o->page_slots) * sizeof(*grown));
        o->pages = grown;
        o->page_slots = slots;
    }
    if (!o->pages[page]) {
        o->pages[page] = sqlite3_malloc(len);
        if (!o->pages[page]) {
            return SQLITE_IOERR_NOMEM;
        }
    }
    memcpy(o->pages[page], src, (size_t)len);
    if (at + len > o->end) {
        o->end = at + len;
    }
    return SQLITE_OK;
}

/* Only a vacuum or a journal playback shrinks a database; the overlay runs neither. */
static int bm_overlay_truncate(sqlite3_file *f, sqlite3_int64 size) {
    (void)f;
    (void)size;
    return SQLITE_IOERR_TRUNCATE;
}

static int bm_overlay_sync(sqlite3_file *f, int flags) {
    (void)f;
    (void)flags;
    return SQLITE_OK;
}

static int bm_overlay_file_size(sqlite3_file *f, sqlite3_int64 *size) {
    bm_overlay *o = (bm_overlay *)f;
    int rc = o->file->pMethods->xFileSize(o->file, size);
    if (rc == SQLITE_OK && o->end > *size) {
        *size = o->end;
    }
    return rc;
}

/* Locks above SHARED guard writes to the file, and there are none. */
static int bm_overlay_lock(sqlite3_file *f, int level) {
    bm_overlay *o = (bm_overlay *)f;
    return level == SQLITE_LOCK_SHARED ? o->file->pMethods->xLock(o->file, level) : SQLITE_OK;
}

static int bm_overlay_unlock(sqlite3_file *f, int level) {
    (void)f;
    (void)level;
    return SQLITE_OK;
}

static int bm_overlay_check_reserved(sqlite3_file *f, int *reserved) {
    bm_overlay *o = (bm_overlay *)f;
    return o->file->pMethods->xCheckReservedLock(o->file, reserved);
}

static int bm_overlay_file_control(sqlite3_file *f, int op, void *arg) {
    (void)f;
    (void)op;
    (void)arg;
    return SQLITE_NOTFOUND;
}

static int bm_overlay_sector_size(sqlite3_file *f) {
    bm_overlay *o = (bm_overlay *)f;
    return o->file->pMethods->xSectorSize(o->file);
}

static int bm_overlay_device(sqlite3_file *f) {
    (void)f;
    return 0;
}

static const sqlite3_io_methods bm_overlay_methods = {
    .iVersion = 1, /* no shared memory, so SQLite refuses a WAL database */
    .xClose = bm_overlay_close,
    .xRead = bm_overlay_read,
    .xWrite = bm_overlay_write,
    .xTruncate = bm_overlay_truncate,
    .xSync = bm_overlay_sync,
    .xFileSize = bm_overlay_file_size,
    .xLock = bm_overlay_lock,
    .xUnlock = bm_overlay_unlock,
    .xCheckReservedLock = bm_overlay_check_reserved,
    .xFileControl = bm_overlay_file_control,
    .xSectorSize = bm_overlay_sector_size,
    .xDeviceCharacteristics = bm_overlay_device,
};

static sqlite3_vfs *bm_real_vfs(sqlite3_vfs *vfs) {
    return (sqlite3_vfs *)vfs->pAppData;
}

static int bm_vfs_open(sqlite3_vfs *vfs, const char *name, sqlite3_file *f, int flags, int *out_flags) {
    sqlite3_vfs *real = bm_real_vfs(vfs);
    if (!name) {
        /* A nameless temporary file, such as a sorter spill. */
        return real->xOpen(real, name, f, flags, out_flags);
    }
    bm_overlay *o = (bm_overlay *)f;
    memset(o, 0, sizeof(*o));
    if (!(flags & SQLITE_OPEN_MAIN_DB)) {
        return SQLITE_CANTOPEN;
    }
    o->file = (sqlite3_file *)(o + 1);
    int rc = real->xOpen(real, name, o->file, SQLITE_OPEN_READONLY | SQLITE_OPEN_MAIN_DB, NULL);
    if (rc == SQLITE_OK) {
        o->base.pMethods = &bm_overlay_methods;
    } else if (o->file->pMethods) {
        o->file->pMethods->xClose(o->file);
    }
    if (out_flags) {
        *out_flags = flags;
    }
    return rc;
}

static int bm_vfs_delete(sqlite3_vfs *vfs, const char *name, int sync_dir) {
    (void)vfs;
    (void)name;
    (void)sync_dir;
    return SQLITE_IOERR_DELETE;
}

static int bm_vfs_access(sqlite3_vfs *vfs, const char *name, int flags, int *out) {
    return bm_real_vfs(vfs)->xAccess(bm_real_vfs(vfs), name, flags, out);
}

static int bm_vfs_full_pathname(sqlite3_vfs *vfs, const char *name, int len, char *out) {
    return bm_real_vfs(vfs)->xFullPathname(bm_real_vfs(vfs), name, len, out);
}

static int bm_vfs_randomness(sqlite3_vfs *vfs, int len, char *out) {
    return bm_real_vfs(vfs)->xRandomness(bm_real_vfs(vfs), len, out);
}

static int bm_vfs_sleep(sqlite3_vfs *vfs, int us) {
    return bm_real_vfs(vfs)->xSleep(bm_real_vfs(vfs), us);
}

static int bm_vfs_current_time(sqlite3_vfs *vfs, double *out) {
    return bm_real_vfs(vfs)->xCurrentTime(bm_real_vfs(vfs), out);
}

static int bm_vfs_last_error(sqlite3_vfs *vfs, int len, char *out) {
    return bm_real_vfs(vfs)->xGetLastError(bm_real_vfs(vfs), len, out);
}

static int bm_register_overlay_vfs(void) {
    static sqlite3_vfs overlay = {
        .iVersion = 1,
        .zName = "bm-overlay",
        .xOpen = bm_vfs_open,
        .xDelete = bm_vfs_delete,
        .xAccess = bm_vfs_access,
        .xFullPathname = bm_vfs_full_pathname,
        .xRandomness = bm_vfs_randomness,
        .xSleep = bm_vfs_sleep,
        .xCurrentTime = bm_vfs_current_time,
        .xGetLastError = bm_vfs_last_error,
    };
    int rc = sqlite3_initialize();
    if (rc != SQLITE_OK) {
        return rc;
    }
    sqlite3_mutex *mutex = sqlite3_mutex_alloc(SQLITE_MUTEX_STATIC_APP1);
    sqlite3_mutex_enter(mutex);
    if (!overlay.pAppData) {
        sqlite3_vfs *real = sqlite3_vfs_find(NULL);
        if (real) {
            overlay.szOsFile = (int)sizeof(bm_overlay) + real->szOsFile;
            overlay.mxPathname = real->mxPathname;
            overlay.pAppData = real;
            rc = sqlite3_vfs_register(&overlay, 0);
        } else {
            rc = SQLITE_ERROR;
        }
    }
    sqlite3_mutex_leave(mutex);
    return rc;
}

int32_t bm_sqlite_open_overlay(const uint8_t *path, size_t path_len, uint64_t *out_db) {
    if (!out_db) {
        return SQLITE_MISUSE;
    }
    *out_db = 0;
    int rc = bm_register_overlay_vfs();
    if (rc != SQLITE_OK) {
        return rc;
    }
    char *zpath = bm_dup_nul(path, path_len);
    if (!zpath) {
        return SQLITE_NOMEM;
    }
    sqlite3 *db = NULL;
    rc = sqlite3_open_v2(zpath, &db, SQLITE_OPEN_READWRITE, "bm-overlay");
    free(zpath);
    if (rc == SQLITE_OK) {
        sqlite3_busy_timeout(db, 100);
        /*
         * locking_mode=EXCLUSIVE: SQLite, like the overlay, locks once and not per statement.
         * journal_mode reads the schema, so a locked or torn file fails here.
         */
        rc = sqlite3_exec(db, "PRAGMA locking_mode=EXCLUSIVE; PRAGMA journal_mode=MEMORY", NULL, NULL, NULL);
    }
    if (rc != SQLITE_OK) {
        sqlite3_close(db);
        return rc;
    }
    *out_db = (uint64_t)(uintptr_t)db;
    return SQLITE_OK;
}
