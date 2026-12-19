import re
import unicodedata

def normalize(value):
    return unicodedata.normalize('NFKC', value).casefold().strip().lstrip('#').strip()

def parse_words(value):
    return list(dict.fromkeys(normalize(x) for x in re.split(r'[,\n]+', value) if normalize(x)))[:30]

def blocked(words, channel):
    fields = [normalize(channel['title']), *(normalize(x) for x in channel['tags'])]
    return any(re.search(r'(?<!\w)' + re.escape(normalize(w)) + r'(?!\w)', f)
               for w in words if normalize(w) for f in fields)

def compatible(a, b, allow_same_owner=False):
    return (a['id'] != b['id'] and (allow_same_owner or a['owner_id'] != b['owner_id'])
            and a['is_active'] and b['is_active']
            and a['subs_count'] >= b['min_subs'] and b['subs_count'] >= a['min_subs']
            and not blocked(a['dni_words'], b) and not blocked(b['dni_words'], a))
