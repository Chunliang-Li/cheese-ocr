// SPDX-License-Identifier: AGPL-3.0-only
#pragma once
#include "LayoutTypes.hpp"

namespace cheese {
namespace table_markdown_detail {

// Only ASCII syntax bytes change. No Unicode normalization, including on
// combining marks, modifier letters, superscripts and IPA click consonants.
inline void appendText(std::string& out, const std::string& s, bool html) {
    for (std::size_t i=0; i<s.size(); ++i) {
        const char c=s[i];
        switch (c) {
            case '&': out+="&amp;"; break;
            case '<': out+="&lt;"; break;
            case '>': out+="&gt;"; break;
            case '"': out+="&quot;"; break;
            case '\'': out+="&#39;"; break;
            case '\r':
                if (i+1<s.size() && s[i+1]=='\n') ++i;
                [[fallthrough]];
            case '\n': out+="<br>"; break;
            case '\t': out+="&#9;"; break;
            // Disable GFM autolinks in OCR data without escaping ordinary
            // phonetic colons or decimal points elsewhere in the table.
            case ':':
                if (!html && s.compare(i,3,"://")==0) out+='\\';
                out+=c;
                break;
            case '.':
                if (!html && i>=3 && (s.compare(i-3,3,"www")==0 || s.compare(i-3,3,"WWW")==0))
                    out+='\\';
                out+=c;
                break;
            case ' ':
                // Markdown trims cell edges. Protect intentional padding.
                if (i==0 || i+1==s.size() || s[i-1]==' ') out+="&#32;";
                else out+=c;
                break;
            case '|': case '\\': case '*': case '_': case '~': case '`':
            case '[': case ']': case '$': case '@':
                if (html) {
                    // Raw HTML blocks do not consume Markdown backslash escapes.
                    out+="&#";
                    out+=std::to_string(static_cast<unsigned char>(c));
                    out+=';';
                } else {
                    out+='\\';
                    out+=c;
                }
                break;
            default: out+=c;
        }
    }
}
} // namespace table_markdown_detail

// Return a single Markdown block without trailing whitespace. Cell geometry
// does not participate in the check: rows and columns describe the logical
// grid, and every grid position has a (possibly empty) edited string.
inline std::string markdownTable(int rows, int cols, const std::vector<Cell>& cells,
                                 const std::vector<std::string>& texts) {
    if (rows<=0 || cols<=0 || cells.empty() || cells.size()>texts.size()) return {};
    const auto width=static_cast<std::size_t>(cols);
    if (texts.size()%width || texts.size()/width!=static_cast<std::size_t>(rows)) return {};

    std::vector<const Cell*> owner(texts.size(),nullptr);
    bool html=false, editedCovered=false;
    for (const auto& c:cells) {
        // Check by subtraction so oversized or malicious spans cannot overflow.
        if (c.row<0 || c.col<0 || c.rs<1 || c.cs<1 ||
            c.row>rows-c.rs || c.col>cols-c.cs) return {};
        if (c.rs>1 || c.cs>1) html=true;
        for (int y=c.row; y<c.row+c.rs; ++y) for (int x=c.col; x<c.col+c.cs; ++x) {
            const auto i=width*y+x;
            if (owner[i] || texts[i].find('\0')!=std::string::npos) return {};
            owner[i]=&c;
            if ((x!=c.col || y!=c.row) && !texts[i].empty()) editedCovered=true;
        }
    }
    if (std::find(owner.begin(),owner.end(),nullptr)!=owner.end()) return {};
    // In a merged layout there is no HTML cell for a covered slot. Flatten
    // only after validating all spans, so no user edit disappears silently.
    html=html && !editedCovered;

    std::string out;
    if (html) out+="<table>\n";
    for (int y=0; y<rows; ++y) {
        if (y) out+='\n';
        out+=html ? "<tr>" : "|";
        for (int x=0; x<cols; ++x) {
            const auto i=width*y+x;
            const Cell& c=*owner[i];
            if (html) {
                if (y!=c.row || x!=c.col) continue;
                out+=y==0 ? "<th" : "<td";
                if (c.rs>1) out+=" rowspan=\""+std::to_string(c.rs)+"\"";
                if (c.cs>1) out+=" colspan=\""+std::to_string(c.cs)+"\"";
                out+='>';
            } else out+=' ';
            table_markdown_detail::appendText(out,texts[i],html);
            if (html) out+=y==0 ? "</th>" : "</td>";
            else out+=" |";
        }
        // A header may span into body rows. One HTML row group keeps such
        // spans valid even when the first row contains header cells.
        if (html) out+="</tr>";
        else if (!y) {
            out+="\n|";
            for (int x=0; x<cols; ++x) out+=" --- |";
        }
    }
    if (html) out+="\n</table>";
    return out;
}
} // namespace cheese
