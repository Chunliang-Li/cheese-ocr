"""Optional printed-example transcription convention. No model, page IDs or lexicon.

Never changes the reference or replaces the raw predictions. In particular,
never use NFKC: it turns phonetic superscripts into ordinary digits/letters.
"""
import re
from copy import deepcopy

_TONES = '⁰¹²³⁴⁵⁶⁷⁸⁹˥˦˧˨˩'
_ONSET = r'[a-zA-Z\u00c0-\u024f\u0250-\u02ff]'
_EXAMPLE = re.compile(r'^[（(](\d{1,3})[）)]\s*(?=' + _ONSET + ')')
_DOT = re.compile(r'^(\d{1,2})．\s*(?=' + _ONSET + ')')
_QUESTION = re.compile('(?<=['+_TONES+'])？')
_COMMA = re.compile('(?<=['+_TONES+'])， *' + '(?='+_ONSET+')')
_FOLIO = re.compile(r'\s*[．·.]\s*([0-9]{2,4})\s*[．·.]$')


def typeset(text, first=False, policy='examples'):
    if policy not in ('raw','spacing','examples'):
        raise ValueError('Invalid typesetting option')
    if policy=='raw':return text
    line=re.sub('[ \u3000\u00a0]+',' ',text).strip(' ')
    if policy=='spacing':return line
    if first and re.search('[\u3400-\u9fff]',line):
        line=_FOLIO.sub(r' · \1 ·',line)
    if sum(c in _TONES for c in line)>=2:
        line=_EXAMPLE.sub(r'(\1) ',line)
        line=_COMMA.sub(', ',_QUESTION.sub('?',line))
    return _DOT.sub(r'\1. ',line)


def render(predictions,policy):
    corrected=deepcopy(predictions)
    for page in corrected.values():
        page['lines']=[typeset(t,i==0,policy) for i,t in enumerate(page['lines'])]
    return corrected
