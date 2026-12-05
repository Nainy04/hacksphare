"""Customer-facing message templates (English + Roman Urdu). Numbers are always filled in by code."""
from __future__ import annotations


def rs(x: float) -> str:
    return f"Rs {x:,.0f}" if float(x).is_integer() else f"Rs {x:,.2f}"


T = {
    "greeting": {"en": "Assalam o alaikum! Send your list as text, a voice note or a photo and I'll prepare the order.",
                 "ur": "Wa alaikum assalam! Apni list text, voice note ya photo mein bhej dein, main order tayyar kar deta hoon."},
    "sanity": {"en": "That is {qty} {unit} of {item}. Did you mean {sug} {unit}?",
               "ur": "Yeh {qty} {unit} {item} hai. Kya aap ka matlab {sug} {unit} tha?"},
    "unit_conflict": {"en": "For {item}, did you mean {a} or {b}?",
                      "ur": "{item} ke liye: {a} ya {b}?"},
    "choose_product": {"en": "Which {phrase} would you like? {opts}",
                       "ur": "Kaun sa {phrase} chahiye? {opts}"},
    "history_confirm": {"en": "Last time you took {qty} {item}. Same?",
                        "ur": "Pichli baar aap ne {qty} {item} liya tha. Wohi bhej dein?"},
    "repeat_confirm": {"en": "Last time: {items}. Same?", "ur": "Pichli dafa: {items}. Wohi bhej dein?"},
    "substitute": {"en": "{prefix}{item} is out of stock. {sub} is {diff} ({price}/{unit}). OK?",
                   "ur": "{prefix}{item} stock mein nahi hai. {sub} {diff} hai ({price}/{unit}). Theek hai?"},
    "history_prefix": {"en": "Last time you took {qty} {item}. ", "ur": "Pichli baar aap ne {qty} {item} liya tha. "},
    "partial_stock": {"en": "Only {avail} of {item} is in stock. Send {avail}?",
                      "ur": "{item} sirf {avail} stock mein hai. {avail} bhej dein?"},
    "low_confidence": {"en": "Just to be sure: {qty} {item}?", "ur": "Tasdeeq ke liye: {qty} {item}?"},
    "ask_quantity": {"en": "How much {item} do you need?", "ur": "{item} kitna chahiye?"},
    "confirm_order": {"en": "Your order:\n{lines}\nTotal: *{total}*{disc}\nPayment: {pay}\nConfirm?",
                      "ur": "Aap ka order:\n{lines}\nTotal: *{total}*{disc}\nPayment: {pay}\nConfirm kar dein?"},
    "confirmed": {"en": "Order #{id} confirmed. Total {total}. Your invoice is attached.",
                  "ur": "Order #{id} confirm ho gaya. Total {total}. Invoice saath hai."},
    "owner_approval": {"en": "Thanks! {reason_short} needs the owner's approval. I've sent it to them and will update you here.",
                       "ur": "Shukriya! {reason_short} ke liye owner ki manzoori zaroori hai. Request bhej di hai, jawab yahin milega."},
    "credit_wait_list": {"en": " Meanwhile, please send your item list.", "ur": " Tab tak apni list bhej dein."},
    "complaint": {"en": "Sorry about that. I've passed your complaint to the owner, who will contact you shortly.",
                  "ur": "Maazrat! Aap ki shikayat owner tak pohncha di hai, woh jald aap se rabta karenge."},
    "out_of_scope": {"en": "I've forwarded your question to the owner, who will reply here.",
                     "ur": "Aap ka sawal owner ko bhej diya hai, woh yahin jawab denge."},
    "price_dispute": {"en": "I've sent your billing concern to the owner to review.",
                      "ur": "Aap ka bill ka masla owner ko bhej diya hai, woh check karenge."},
    "price_inquiry": {"en": "Current rates:\n{lines}\nSend your list whenever you're ready!",
                      "ur": "Aaj ke rates:\n{lines}\nOrder bhejna ho to list likh dein!"},
    "duplicate": {"en": "You sent this same order {ago}s ago (Order #{id}). I've ignored the repeat. Reply 'new order' if you want it twice.",
                  "ur": "Yeh order aap {ago} second pehle bhej chuke hain (Order #{id}). Dobara wala ignore kar diya. Do dafa chahiye to 'new order' likhein."},
    "packed_edit": {"en": "Order #{id} is already packed, so I can't change it myself. I've asked the owner and will confirm here.",
                    "ur": "Order #{id} pack ho chuka hai, is liye main khud tabdeeli nahi kar sakta. Owner se poocha hai, jawab yahin milega."},
    "edited": {"en": "Order #{id} updated (v{v}):\n{lines}\nNew total: *{total}* (was {old}). Updated invoice attached.",
               "ur": "Order #{id} update ho gaya (v{v}):\n{lines}\nNaya total: *{total}* (pehle {old}). Naya invoice saath hai."},
    "no_order": {"en": "I couldn't find an open order to change. Please send your list.",
                 "ur": "Koi khula order nahi mila. Apni list bhej dein."},
    "no_history": {"en": "I don't have a previous order for this number yet. Please send your list.",
                   "ur": "Is number ka pichla order nahi mila. Apni list bhej dein."},
    "not_understood": {"en": "Sorry, I couldn't make out the items. Could you send them again, one per line?",
                       "ur": "Maazrat, items samajh nahi aaye. Dobara bhej dein, har item alag line mein?"},
    "unavailable": {"en": "Not available: {items}.", "ur": "Dastiyab nahi: {items}."},
    "cancelled": {"en": "Order #{id} cancelled.", "ur": "Order #{id} cancel kar diya gaya."},
    "change_what": {"en": "Okay, what would you like to change?", "ur": "Theek hai, kya tabdeel karna hai?"},
    "irrelevant_image": {"en": "Sorry, I couldn't identify a grocery list or grocery items in this image. Please upload a picture of your shopping list or tell me what you need.",
                         "ur": "Maazrat, is tasveer mein koi grocery list ya saman nazar nahi aaya. Apni list ki tasveer bhejein ya likh kar bata dein kya chahiye."},
    "image_unreadable": {"en": "I can see a list but couldn't read the items clearly. Could you send a clearer photo or type them?",
                         "ur": "List nazar aa rahi hai lekin items saaf parhe nahi ja rahe. Behtar tasveer bhejein ya likh kar bata dein."},
    "audio_empty": {"en": "I couldn't make out any words in the voice note. Please record again a little closer to the phone.",
                    "ur": "Voice note mein baat samajh nahi aayi. Phone ke qareeb ho kar dobara record karein."},
    "unreadable": {"en": "Couldn't read: {items}. Please type these if you need them.",
                   "ur": "Yeh parha nahi ja saka: {items}. Agar chahiye to likh kar bhej dein."},
    "ai_down_media": {"en": "I couldn't process this voice note/photo right now. Please type your list.",
                      "ur": "Abhi yeh voice note/photo process nahi ho saka. Meharbani kar ke list type kar dein."},
    "nothing_pending": {"en": "Noted. Send your list whenever you're ready.", "ur": "Theek hai. Jab chahein list bhej dein."},
    "edit_sanity": {"en": "That is {qty} {unit} of {item}. Did you mean {sug} {unit}? Please send the change again.",
                    "ur": "Yeh {qty} {unit} {item} hai. Kya {sug} {unit} matlab tha? Tabdeeli dobara bhej dein."},
    "edit_stock": {"en": "I can't make that change: {err}.", "ur": "Yeh tabdeeli nahi ho sakti: {err}."},
    "credit_ok": {"en": "You have {left} left in your credit limit. Send your list.",
                  "ur": "Aap ki credit limit mein {left} baqi hain. List bhej dein."},
}

YES_NO = [{"label": "Haan / Yes", "value": "yes"}, {"label": "Nahi / No", "value": "no"}]


def lang_key(lang: str) -> str:
    return "en" if lang == "english" else "ur"


def t(key: str, lang: str, **kw) -> str:
    return T[key][lang_key(lang)].format(**kw)
