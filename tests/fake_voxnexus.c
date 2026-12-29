/* Test double for the pinned C API. Does not perform translation. */
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>
#include <time.h>

struct params {
    int32_t n_threads, n_threads_batch, n_gpu_layers, max_input_tokens, max_output_tokens;
    float repetition_penalty;
    bool use_mmap;
    int32_t poll;
};
struct result {
    char *text;
    int32_t n_input_tokens, n_output_tokens;
    bool truncated;
    double t_encode_ms, t_first_token_ms, t_decode_ms, t_total_ms;
};
struct context { atomic_bool cancel; };
typedef bool (*progress)(const char *, void *);

static atomic_int running, peak, loaded;

const char *voxnexus_mt_last_error(void) { return "test initialization error"; }
const char *voxnexus_mt_version(void) { return "0.1.3"; }
struct params voxnexus_mt_default_params(void) {
    return (struct params){2, 2, 0, 512, 512, 1.0, true, 0};
}
void voxnexus_mt_set_log_level(int level) { (void)level; }
int voxnexus_mt_init(const char *path, const struct params *p, struct context **ctx) {
    if (!path || !p || p->max_input_tokens != 512) return 1;
    *ctx = calloc(1, sizeof(**ctx));
    if (!*ctx) return 2;
    atomic_init(&(*ctx)->cancel, false);
    atomic_fetch_add(&loaded, 1);
    return 0;
}
void voxnexus_mt_free(struct context *ctx) { free(ctx); atomic_fetch_sub(&loaded, 1); }
void voxnexus_mt_cancel(struct context *ctx) { atomic_store(&ctx->cancel, true); }
int32_t voxnexus_mt_n_languages(const struct context *ctx) { (void)ctx; return 5; }
const char *voxnexus_mt_language_model_code(const struct context *ctx, int32_t i) {
    (void)ctx;
    const char *langs[] = {"eng_Latn", "ukr_Cyrl", "deu_Latn", "jpn_Jpan", "rus_Cyrl"};
    return langs[i];
}
void voxnexus_mt_result_free(struct result *out) { free(out->text); out->text = NULL; }
int fake_peak(void) { return atomic_load(&peak); }
int fake_loaded(void) { return atomic_load(&loaded); }
void fake_reset_peak(void) { atomic_store(&peak, 0); }

int voxnexus_mt_translate_stream(struct context *ctx, const char *text,
    const char *source, const char *target, progress cb, void *data, struct result *out) {
    memset(out, 0, sizeof(*out));
    atomic_store(&ctx->cancel, false);
    int current = atomic_fetch_add(&running, 1) + 1;
    int prev = atomic_load(&peak);
    while (current > prev && !atomic_compare_exchange_weak(&peak, &prev, current)) {}
    int code = 0;
    (void)source; (void)target;
    int steps = !strcmp(text, "slow") ? 100 : 8;
    for (int i = 0; i < steps; i++) {
        nanosleep(&(struct timespec){0, 10000000}, NULL);
        if (atomic_load(&ctx->cancel) || !cb(text, data)) { code = 7; goto done; }
    }
    if (!strcmp(text, "too long")) { code = 5; goto done; }
    if (!strcmp(text, "native error")) { code = 6; goto done; }
    out->text = strdup(text);
    out->n_input_tokens = 13;
    out->n_output_tokens = 9;
    out->truncated = !strcmp(text, "truncated");
    out->t_first_token_ms = 10.0;
    out->t_total_ms = 80.0;
done:
    atomic_fetch_sub(&running, 1);
    return code;
}
