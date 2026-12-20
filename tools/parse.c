// Read one UTF-8 buffer. Only line numbers cross the process boundary:
// Sublime offsets count Unicode characters, Tree-sitter offsets count bytes.
#include <tree_sitter/api.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const TSLanguage *tree_sitter_writerly(void);

int main(void) {
    size_t used = 0, cap = 65536;
    char *input = malloc(cap);
    if (!input) return 1;
    for (;;) {
        size_t n = fread(input + used, 1, cap - used, stdin);
        if (!n) break;
        used += n;
        if (used == cap) {
            if (cap > UINT32_MAX / 2) return 1;
            cap *= 2;
            char *next = realloc(input, cap);
            if (!next) return 1;
            input = next;
        }
    }
    if (ferror(stdin)) return 1;
    TSParser *parser = ts_parser_new();
    if (!parser || !ts_parser_set_language(parser, tree_sitter_writerly())) return 1;
    TSTree *tree = ts_parser_parse_string(parser, NULL, input, (uint32_t)used);
    if (!tree) return 1;
    TSNode root = ts_tree_root_node(tree);
    TSTreeCursor cursor = ts_tree_cursor_new(root);
    bool recover = ts_node_has_error(root);
    while (!recover) {
        TSNode node = ts_tree_cursor_current_node(&cursor);
        const char *type = ts_node_type(node);
        if (!strcmp(type, "invalid_indentation") || !strcmp(type, "unclosed_fence")) {
            recover = true;
            break;
        }
        if (!strcmp(type, "attribute") || !strcmp(type, "commented_attribute") ||
            !strcmp(type, "opening_fence") || !strcmp(type, "closing_fence")) {
            printf("%u %s\n", ts_node_start_point(node).row, type);
        } else if (strcmp(type, "paragraph") && ts_tree_cursor_goto_first_child(&cursor)) {
            continue;
        }
        while (!ts_tree_cursor_goto_next_sibling(&cursor)) {
            if (!ts_tree_cursor_goto_parent(&cursor)) goto done;
        }
    }
done:
    puts(recover ? "recover" : "ok");
    ts_tree_cursor_delete(&cursor);
    ts_tree_delete(tree);
    ts_parser_delete(parser);
    free(input);
    return 0;
}
