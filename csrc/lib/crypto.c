/* crypto.c – Signaturen für Pakete und Repository-Indizes */
#define _GNU_SOURCE
#include "crypto.h"

#include <dirent.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

int crypto_init(void) {
    if (sodium_init() < 0) {
        set_error("libsodium konnte nicht initialisiert werden");
        return -1;
    }
    return 0;
}

static void make_id(const unsigned char *pk, char out[17]) {
    char h[65];
    sha256_hex(pk, crypto_sign_PUBLICKEYBYTES, h);
    memcpy(out, h, 16);
    out[16] = 0;
}

static char *b64(const unsigned char *d, size_t n) {
    size_t len = sodium_base64_ENCODED_LEN(n, sodium_base64_VARIANT_ORIGINAL);
    char *s = xmalloc(len);
    sodium_bin2base64(s, len, d, n, sodium_base64_VARIANT_ORIGINAL);
    return s;
}
static int unb64(const char *s, unsigned char *out, size_t want) {
    size_t n = 0;
    if (sodium_base642bin(out, want, s, strlen(s), " \n\r\t", &n, NULL, sodium_base64_VARIANT_ORIGINAL) ||
        n != want)
        return -1;
    return 0;
}

/* Liest "magic\nschlüssel: wert\n..." */
static int read_kv(const char *path, const char *magic, hmap *out) {
    char *buf;
    if (read_file(path, &buf, NULL)) return -1;
    hm_init(out);
    char *save = NULL;
    int first = 1, ok = 0;
    for (char *line = strtok_r(buf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        if (first) {
            ok = strcmp(str_trim(line), magic) == 0;
            first = 0;
            continue;
        }
        char *c = strchr(line, ':');
        if (!c) continue;
        *c = 0;
        hm_set(out, str_trim(line), xstrdup(str_trim(c + 1)));
    }
    free(buf);
    if (!ok) {
        set_error("%s: kein gültiges Schlüsselformat (%s)", path, magic);
        return -1;
    }
    return 0;
}
static void kv_free(hmap *m) {
    HM_FOREACH(m, i) free(m->vals[i]);
    hm_free(m);
}

int seckey_generate(seckey *k, const char *comment) {
    crypto_sign_keypair(k->pk, k->sk);
    make_id(k->pk, k->id);
    k->comment = xstrdup(comment ? comment : "");
    return 0;
}

int seckey_load(const char *path, seckey *k) {
    hmap m;
    if (read_kv(path, "syp-secret-key v1", &m)) return -1;
    const char *seed64 = hm_get(&m, "seed");
    unsigned char seed[crypto_sign_SEEDBYTES];
    if (!seed64 || unb64(seed64, seed, sizeof seed)) {
        kv_free(&m);
        set_error("%s: ungültiger geheimer Schlüssel", path);
        return -1;
    }
    crypto_sign_seed_keypair(k->pk, k->sk, seed);
    sodium_memzero(seed, sizeof seed);
    make_id(k->pk, k->id);
    const char *c = hm_get(&m, "comment");
    k->comment = xstrdup(c ? c : "");
    kv_free(&m);
    return 0;
}

int seckey_save(const seckey *k, const char *secret_path, const char *public_path) {
    unsigned char seed[crypto_sign_SEEDBYTES];
    crypto_sign_ed25519_sk_to_seed(seed, k->sk);
    char *s64 = b64(seed, sizeof seed), *p64 = b64(k->pk, sizeof k->pk);
    sodium_memzero(seed, sizeof seed);
    char *sec = xasprintf("syp-secret-key v1\nid: %s\nseed: %s\ncomment: %s\n", k->id, s64, k->comment);
    char *pub = xasprintf("syp-public-key v1\nid: %s\nkey: %s\ncomment: %s\n", k->id, p64, k->comment);
    char *d = path_dirname(secret_path);
    mkdir_p(d, 0700);
    free(d);
    int rc = write_file(secret_path, sec, strlen(sec), 0600) || write_file(public_path, pub, strlen(pub), 0644);
    sodium_memzero(sec, strlen(sec));
    free(sec);
    free(pub);
    free(s64);
    free(p64);
    return rc ? -1 : 0;
}

int pubkey_load(const char *path, pubkey *k) {
    hmap m;
    if (read_kv(path, "syp-public-key v1", &m)) return -1;
    const char *key64 = hm_get(&m, "key"), *id = hm_get(&m, "id");
    if (!key64 || unb64(key64, k->pk, sizeof k->pk)) {
        kv_free(&m);
        set_error("%s: ungültiger öffentlicher Schlüssel", path);
        return -1;
    }
    make_id(k->pk, k->id);
    if (id && *id && strcmp(id, k->id)) {
        kv_free(&m);
        set_error("Schlüssel-ID passt nicht zum Schlüssel: %s", path);
        return -1;
    }
    const char *c = hm_get(&m, "comment");
    k->comment = xstrdup(c ? c : "");
    kv_free(&m);
    return 0;
}

static int cmpname(const void *a, const void *b) {
    return strcmp((*(struct dirent *const *)a)->d_name, (*(struct dirent *const *)b)->d_name);
}

/* Zertifikat: ein (offline gehaltener) Root-Schlüssel bestätigt einen Signaturschlüssel bis zu einem Datum.
 * Signiert wird genau dieser Text: "syp-key-cert v1\nid: ID\nkey: B64\nexpires: JJJJ-MM-TT\n". */
static char *cert_message(const pubkey *k, const char *expires) {
    char *p64 = b64(k->pk, sizeof k->pk);
    char *m = xasprintf("syp-key-cert v1\nid: %s\nkey: %s\nexpires: %s\n", k->id, p64, expires);
    free(p64);
    return m;
}

static int valid_date(const char *d) {
    if (!d || strlen(d) != 10 || d[4] != '-' || d[7] != '-') return 0;
    for (int i = 0; i < 10; i++)
        if (i != 4 && i != 7 && (d[i] < '0' || d[i] > '9')) return 0;
    return 1;
}

int cert_create(const seckey *root, const pubkey *k, const char *expires, const char *out) {
    if (!valid_date(expires)) {
        set_error("Ablaufdatum im Format JJJJ-MM-TT angeben (--expires)");
        return -1;
    }
    char *msg = cert_message(k, expires);
    unsigned char sig[crypto_sign_BYTES];
    crypto_sign_detached(sig, NULL, (const unsigned char *)msg, strlen(msg), root->sk);
    char *s64 = b64(sig, sizeof sig), *p64 = b64(k->pk, sizeof k->pk);
    char *txt = xasprintf("syp-key-cert v1\nid: %s\nkey: %s\nexpires: %s\nroot: %s\nsig: %s\n", k->id, p64,
                          expires, root->id, s64);
    int rc = write_file(out, txt, strlen(txt), 0644);
    free(msg);
    free(s64);
    free(p64);
    free(txt);
    return rc ? -1 : 0;
}

/* 0 = gültig; sonst set_error. today: "JJJJ-MM-TT" (UTC) */
int cert_check(const keyring *roots, const pubkey *k, const char *path, const char *today) {
    hmap m;
    if (read_kv(path, "syp-key-cert v1", &m)) return -1;
    const char *id = hm_get(&m, "id"), *exp = hm_get(&m, "expires"), *rid = hm_get(&m, "root"),
               *s64 = hm_get(&m, "sig");
    int rc = -1;
    unsigned char raw[crypto_sign_BYTES];
    const pubkey *root = NULL;
    for (size_t i = 0; rid && i < roots->n; i++)
        if (!strcmp(roots->keys[i].id, rid)) root = &roots->keys[i];
    if (!id || strcmp(id, k->id)) set_error("%s: Zertifikat gehört zu einem anderen Schlüssel", path);
    else if (!valid_date(exp)) set_error("%s: ungültiges Ablaufdatum", path);
    else if (!root) set_error("%s: unbekannter Root-Schlüssel '%s'", path, rid ? rid : "");
    else if (!s64 || unb64(s64, raw, sizeof raw)) set_error("%s: Signatur fehlt", path);
    else {
        char *msg = cert_message(k, exp);
        if (crypto_sign_verify_detached(raw, (const unsigned char *)msg, strlen(msg), root->pk))
            set_error("%s: Signatur des Root-Schlüssels ungültig", path);
        else if (strcmp(exp, today) < 0) set_error("%s: abgelaufen am %s", path, exp);
        else rc = 0;
        free(msg);
    }
    kv_free(&m);
    return rc;
}

/* Lädt DIR/NAME.pub (sortiert); paths (optional) erhält je Schlüssel den Dateipfad */
static void load_pubs(const char *dir, keyring *kr, char ***paths) {
    kr->keys = NULL;
    kr->n = 0;
    if (paths) *paths = NULL;
    struct dirent **list;
    int n = scandir(dir, &list, NULL, NULL);
    if (n < 0) return;
    qsort(list, (size_t)n, sizeof *list, cmpname);
    for (int i = 0; i < n; i++) {
        if (str_ends(list[i]->d_name, ".pub")) {
            char *p = path_join(dir, list[i]->d_name);
            pubkey k;
            if (pubkey_load(p, &k) == 0) {
                kr->keys = xrealloc(kr->keys, (kr->n + 1) * sizeof(pubkey));
                if (paths) {
                    *paths = xrealloc(*paths, (kr->n + 1) * sizeof(char *));
                    (*paths)[kr->n] = p;
                    p = NULL;
                }
                kr->keys[kr->n++] = k;
            } else {
                fprintf(stderr, "Warnung: %s\n", last_error());
            }
            free(p);
        }
        free(list[i]);
    }
    free(list);
}

/* Signaturschlüssel aus DIR/NAME.pub. Liegen Root-Schlüssel in DIR/root/NAME.pub, gilt ein Signaturschlüssel nur mit
 * gültigem, nicht abgelaufenem Zertifikat DIR/NAME.pub.cert eines dieser Root-Schlüssel (Datum in UTC).
 * Root-Schlüssel selbst signieren keine Pakete. */
void keyring_load_dir(const char *dir, keyring *kr) {
    char **paths = NULL;
    load_pubs(dir, kr, &paths);
    size_t npaths = kr->n;
    char *rd = path_join(dir, "root");
    keyring roots;
    load_pubs(rd, &roots, NULL);
    free(rd);
    if (roots.n) {
        char today[11];
        time_t t = time(NULL);
        strftime(today, sizeof today, "%Y-%m-%d", gmtime(&t));
        size_t keep = 0;
        for (size_t i = 0; i < kr->n; i++) {
            char *cp = xasprintf("%s.cert", paths[i]);
            if (cert_check(&roots, &kr->keys[i], cp, today) == 0) {
                kr->keys[keep++] = kr->keys[i];
            } else {
                fprintf(stderr, "Warnung: Schlüssel %s nicht vom Root-Schlüssel bestätigt – ignoriert (%s)\n",
                        kr->keys[i].id, last_error());
                free(kr->keys[i].comment);
            }
            free(cp);
        }
        kr->n = keep;
        for (size_t i = 0; i < roots.n; i++) free(roots.keys[i].comment);
        free(roots.keys);
    }
    for (size_t i = 0; i < npaths; i++) free(paths[i]);
    free(paths);
}

jval *sign_data(const seckey *k, const void *data, size_t len) {
    unsigned char sig[crypto_sign_BYTES];
    crypto_sign_detached(sig, NULL, data, len, k->sk);
    jval *o = jobj();
    jset(o, "key_id", jstr(k->id));
    jset(o, "alg", jstr("ed25519"));
    jset(o, "sig", jstr_own(b64(sig, sizeof sig)));
    return o;
}

const pubkey *verify_data(const keyring *kr, const void *data, size_t len, const jval *sig) {
    const char *kid = jgets(sig, "key_id", NULL), *s64 = jgets(sig, "sig", NULL);
    if (!kid) {
        set_error("Nicht signiert");
        return NULL;
    }
    for (size_t i = 0; i < kr->n; i++) {
        if (strcmp(kr->keys[i].id, kid)) continue;
        unsigned char raw[crypto_sign_BYTES];
        if (!s64 || unb64(s64, raw, sizeof raw) ||
            crypto_sign_verify_detached(raw, data, len, kr->keys[i].pk)) {
            set_error("Signatur ungültig");
            return NULL;
        }
        return &kr->keys[i];
    }
    set_error("Unbekannter Signaturschlüssel '%s'", kid);
    return NULL;
}

int sign_file(const seckey *k, const char *path) {
    char *data;
    size_t len;
    if (read_file(path, &data, &len)) return -1;
    jval *s = sign_data(k, data, len);
    char *js = json_dump(s, 0, 0);
    char *sp = xasprintf("%s.sig", path);
    int rc = write_file(sp, js, strlen(js), 0644);
    free(data);
    free(js);
    free(sp);
    json_free(s);
    return rc;
}

const pubkey *verify_file(const keyring *kr, const char *path) {
    char *sp = xasprintf("%s.sig", path), *sigtxt, *data;
    size_t slen, dlen;
    if (read_file(sp, &sigtxt, &slen)) {
        set_error("Signatur fehlt: %s", sp);
        free(sp);
        return NULL;
    }
    free(sp);
    jval *sig = json_parse(sigtxt, slen);
    free(sigtxt);
    if (!sig) return NULL;
    if (read_file(path, &data, &dlen)) {
        json_free(sig);
        return NULL;
    }
    const pubkey *k = verify_data(kr, data, dlen, sig);
    free(data);
    json_free(sig);
    return k;
}
