# 6. Model til forudsigelse af fejl på ladestandere

## Resultat
Modellen forudsiger hver time, om en stander går i fejl inden for 24 timer. Testperioden er 12. februar til 1. marts 2026.

| Model | Recall (timer) | Præcision (timer) | Fejl fundet | Falske alarmepisoder pr. dag |
|---|---:|---:|---:|---:|
| Logistisk regression | 0,70 | 0,34 | 38 af 52 | ca. 4 |
| Random forest | 0,69 | 0,36 | 40 af 52 | ca. 14 |
| Simpel regel: fejlkode seneste 24 timer | 0,79 | 0,04 | 46 af 52 | ca. 47 |

En fejl regnes som fundet, hvis der var mindst én alarm i de 24 timer før den. En alarmepisode er sammenhængende alarmtimer på samme stander; den er falsk, hvis ingen af timerne efterfølges af en fejl inden for 24 timer.

## Valg af model
Vi vælger **logistisk regression**. Den havde den højeste F2-score på valideringsperioden (0,51 mod 0,50 for random forest), hvor recall vægtes højere end præcision. Forskellen er lille. På testperioden har de to modeller næsten samme recall og præcision, men logistisk regression giver færre falske alarmepisoder og er lettere at forklare. Random forest finder til gengæld to fejl mere og har højere average precision (0,52 mod 0,25), så den er et relevant alternativ, hvis man kun vil handle på de sikreste alarmer.

## Vigtigste begrænsning
Begge modeller fandt alle 38 testfejl med forudgående varsel, men næsten ingen af de 14 uden varsel (logistisk regression 0, random forest 2). Modellen kan derfor primært bruges til fejl, der viser tegn i data på forhånd.

## Metode
- Features pr. stander fra de seneste 24 timer: gennemsnit, standardafvigelse, minimum, maksimum og seneste værdi for effekt, spænding og heartbeat, ændring i effekt, antal udeblevne heartbeats og antal målinger med fejlkode.
- Datarensning: dubletter på stander og tidspunkt fjernet (4.218 rækker). Spænding uden for 300-500 V og effekt uden for 0-400 kW regnes som sensorfejl (antagne grænser). Manglende målinger tæller som udeblevet heartbeat.
- Timer, hvor standeren allerede er i fejl, indgår ikke.
- Tidsopdeling: de første 42 dage til træning, resten til test. Alarmtærsklen er valgt på de sidste 10 af de 42 dage, hvorefter modellen er trænet på hele perioden. 24 timer før hver grænse er udeladt.
- Accuracy bruges ikke, da kun ca. 2 % af testtimerne er positive.

Data er syntetiske, så resultaterne kan ikke uden videre overføres til virkelige standere.
Kørt med pandas 3.1.2, scikit-learn 1.10.0.
