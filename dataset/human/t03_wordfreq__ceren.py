from collections import Counter

def top_words(text, k):
    clean = text.lower().replace(",", " ").replace(".", " ").replace("!", " ").replace("?", " ")
    sayac = Counter()
    for word in clean.split():
        sayac[word] += 1
    return sayac.most_common(k)