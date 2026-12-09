"""Keep the real application PI gate; read immutable documents through SQLite."""
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text().replace('#include <errno.h>','#include <errno.h>\n#include <sqlite3.h>')
s=s.replace("static int page_fd;","static sqlite3 *db;\nstatic sqlite3_stmt *lookup;")
i=s.index('    char name[]="/tmp/pc-pages-XXXXXX";')
j=s.index("    for(unsigned m=0;",i)
s=s[:i]+'''    CHECK(!strcmp(sqlite3_libversion(),"3.37.2"));
    CHECK(sqlite3_open(":memory:",&db)==SQLITE_OK);
    CHECK(sqlite3_exec(db,"CREATE TABLE docs(id INTEGER PRIMARY KEY, payload BLOB NOT NULL); BEGIN",NULL,NULL,NULL)==SQLITE_OK);
    sqlite3_stmt *insert;
    CHECK(sqlite3_prepare_v2(db,"INSERT INTO docs VALUES(?,?)",-1,&insert,NULL)==SQLITE_OK);
    unsigned char page[PAGE_BYTES];
    for(unsigned j=0;j<FILE_PAGES;j++) {
        for(unsigned k=0;k<PAGE_BYTES;k++) page[k]=file_byte(j,k);
        CHECK(sqlite3_bind_int(insert,1,j)==SQLITE_OK);
        CHECK(sqlite3_bind_blob(insert,2,page,PAGE_BYTES,SQLITE_TRANSIENT)==SQLITE_OK);
        CHECK(sqlite3_step(insert)==SQLITE_DONE);
        CHECK(sqlite3_reset(insert)==SQLITE_OK);
    }
    CHECK(sqlite3_finalize(insert)==SQLITE_OK);
    CHECK(sqlite3_exec(db,"COMMIT; PRAGMA query_only=ON",NULL,NULL,NULL)==SQLITE_OK);
    CHECK(sqlite3_prepare_v2(db,"SELECT payload FROM docs WHERE id=?",-1,&lookup,NULL)==SQLITE_OK);
'''+s[j:]
i=s.index("    off_t offset="); j=s.index("    reply_generation=seq;",i)
s=s[:i]+'''    CHECK(sqlite3_bind_int(lookup,1,seq%FILE_PAGES)==SQLITE_OK);
    CHECK(sqlite3_step(lookup)==SQLITE_ROW);
    CHECK(sqlite3_column_type(lookup,0)==SQLITE_BLOB && sqlite3_column_bytes(lookup,0)==PAGE_BYTES);
    const void *blob=sqlite3_column_blob(lookup,0);
    CHECK(blob);
    memcpy(bytes,blob,PAGE_BYTES);
    CHECK(sqlite3_step(lookup)==SQLITE_DONE);
    CHECK(sqlite3_reset(lookup)==SQLITE_OK);
'''+s[j:]
s=s.replace("PAGE_SERVICE bytes=16384 pages=64 warm=1 expected=independent","SQL_SERVICE sqlite=3.37.2 documents=64 blob_bytes=16384 expected=independent")
s=s.replace("    CHECK(!close(page_fd));","    CHECK(sqlite3_finalize(lookup)==SQLITE_OK);\n    CHECK(sqlite3_close(db)==SQLITE_OK);")
Path(sys.argv[2]).write_text(s)
