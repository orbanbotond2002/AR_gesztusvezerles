# AR Gesztusvezérlés

Érintésmentes, kiterjesztett valóság (AR) jellegű számítógép-vezérlő rendszer Python nyelven, amely egy hagyományos webkamera képe alapján, kétkezes kézgesztusokkal irányítja a médialejátszást és a Windows ablakrendezést.

## Főbb jellemzők
* **Kétkezes vezérlés:** A jobb kéz a médiát és a hangerőt, a bal kéz az aktív ablak elrendezését kezeli.
* **Testarányos vezérlőzónák:** A vállak pozíciójához igazodó virtuális zónák, amelyek követik a testtartást.
* **Véletlen aktiválás elleni védelem:** 3D mélységi és méretbeli szűrés (csak előrenyújtott kézre reagál), arc-tiltózóna és 0,25 másodperces stabilizálás (debounce).
* **AR HUD visszajelzés:** Üveghatású panelek, töltődő stabilizáló gyűrűk és virtuális hangerő-tekerőgomb.

## Gesztuskészlet

### Jobb kéz (Médiavezérlés)
| Gesztus | Ujjtartás | Művelet |
| :--- | :--- | :--- |
| **3 ujj** | Mutató-, középső és gyűrűsujj fent | Lejátszás / Szünet |
| **V-betű** | Mutató- és középső ujj fent | Következő szám |
| **Kisujj** | Csak a kisujj fent | Előző szám |
| **Ököl** | Minden ujj zárva, hüvelyk behúzva | Némítás |
| **Nyitott tenyér** | Minden ujj kinyújtva | Némítás feloldása |
| **1 ujj (Tekerés)** | Mutatóujj fent + csuklóforgatás | Hangerő fel / le |

### Bal kéz (Ablakkezelés – Windows)
| Gesztus | Ujjtartás | Művelet |
| :--- | :--- | :--- |
| **Nyitott tenyér** | Minden ujj kinyújtva | Teljes képernyő (`Win + Fel`) |
| **Ököl** | Minden ujj zárva, hüvelyk behúzva | Tálcára / Kis méret (`Win + Le`) |
| **Hüvelyk balra** | Ököl + hüvelykujj balra kinyújtva | Ablak balra igazítása (`Win + Balra`) |
| **Hüvelyk jobbra** | Ököl + hüvelykujj jobbra kinyújtva | Ablak jobbra igazítása (`Win + Jobbra`) |

## Telepítés és indítás

1. **Virtuális környezet létrehozása és aktiválása (Windows, Python 3.12):**
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\activate
   ```

2. **Függőségek telepítése:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Program indítása:**
   ```powershell
   python main.py
   ```
   *(Kilépés a `q` billentyűvel.)*
