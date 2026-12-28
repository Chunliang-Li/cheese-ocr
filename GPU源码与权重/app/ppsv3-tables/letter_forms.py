"""Describe original Unicode codepoints without changing recognition output."""
import unicodedata as ud
from functools import lru_cache


@lru_cache(maxsize=32768)
def expand(ch):
    # No NFKD, confusable substitution or phonetic reinterpretation. Do not
    # decompose CJK, Hangul, superscripts, tie bars, or IPA base letters like ɯ.
    if ch.isascii() or not ud.name(ch, "").startswith("LATIN "):
        return ch
    dec = ud.normalize("NFD", ch)
    if (len(dec) > 1 and ud.name(dec[0], "").startswith("LATIN ")
            and all(ud.combining(t) for t in dec[1:])):
        return dec
    return ch


def forms_for(texts):
    for index,s in enumerate(texts,1):
        items=[];i=0
        while i<len(s):
            j=i+1
            while j<len(s) and ud.combining(s[j]):j+=1
            if expand(s[i])!=s[i] or j>i+1 or ud.combining(s[i]):
                if ud.combining(s[i]):kind="独立附标"
                elif expand(s[i])==s[i]:kind="拆写"
                else:kind="整字另带附标" if j>i+1 else "整字"
                items.append(dict(offset=i,form=kind,text=s[i:j],codes=[f"U+{ord(k):04X}" for k in s[i:j]]))
            i=j
        if items:yield dict(box=index,forms=items)
