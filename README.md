# Entur sanntid for Home Assistant

<img src="custom_components/entur_sanntid/brand/icon.png" alt="Entur sanntid" width="96">

Følg neste buss eller tog ved valgte stopp i Norge. Opprett flere oppføringer med egne valg av linjer og retninger, for eksempel én oppføring for bussen hjemmefra og én for toget hjem.

## Installer

1. I Home Assistant 2026.11 eller nyere, åpne **Innstillinger → Markedsplass → Legg til fra lenke**.
2. Lim inn [repoets GitHub-lenke](https://github.com/trondtorsoe/sanntid-buss---ha-integrasjon), velg integrasjon, og installer **Entur sanntid**. Koble til GitHub hvis Markedsplassen ber om det.
3. Start Home Assistant på nytt og åpne **Innstillinger → Enheter og tjenester → Legg til integrasjon → Entur sanntid**.
4. Søk for eksempel etter **Hallset, Trondheim** og velg **buss 3 mot Lohove**, eller søk etter **Bergen stasjon** og velg **tog L4 mot Arna**. Gi oppføringen et navn. Du kan legge til flere forbindelser i samme oppføring eller opprette flere oppføringer.
5. For å endre valgene, åpne menyen for oppføringen under **Enheter og tjenester** og velg **Konfigurer på nytt**.

Skriv **Destinasjonstekst** på samme side som linjevalget. Teksten gjelder alle forbindelser i oppføringen. Tomt felt bruker destinasjonen fra Entur.

## Dashbord og varsler

Legg til kortet **Entur sanntid** på dashbordet og velg oppføringens **Forsinkelse**-sensor. Om kortet ikke vises i menyen etter installasjon, last dashbordet på nytt. Kortet viser statusmeldingen, grafen for den siste timen og de tidligere stoppene Entur rapporterer for avgangen. Grafen bruker målehistorikk som integrasjonen lagrer lokalt i inntil 24 timer. Ny avgang eller manglende sanntid bryter kurven. Tidligere avganger vises i grått.

**Neste ankomst** viser når førstkommende buss eller tog er ventet ved stoppet. **Neste avgang** viser når neste buss eller tog i utvalget etter den første gruppen er ventet ved samme stopp. Avganger som ventes mindre enn 100 sekunder etter den første, vises sammen i **Statusmelding**. **Statusmelding_next** viser avgangene etter den som står i **Statusmelding**, innenfor valgt tidsvindu. Hvis ingen andre avganger er innenfor vinduet, vises neste avgang likevel. To forskjellige avganger kan ha samme klokkeslett. Dashbordkortet viser alle avgangene, inkludert førstkommende. **Stopp igjen** teller stoppene etter siste registrerte passering, inkludert ditt stopp. Én betyr at ditt stopp er det neste. **Neste stopp for kjøretøyet** viser navnet på stoppet, både som egen sensor og ved siden av antallet på dashbordkortet. Når Entur mangler registrerte passeringer, vises et anslag fra forventede tider eller rutetider. Dashbordkortet merker dette som anslag, og sensoren har attributtet `anslag`. Hvis rutedata mangler, er verdien ukjent. **Forsinkelse** og **Forsinkelse - endring** måles i minutter. Endringen sammenligner dagens anslag med det tidligste lagrede sanntidsanslaget de siste 15 minuttene for samme avgang. En negativ endring betyr at kjøretøyet tar inn forsinkelse. Samme forbindelse kan ha ulike avgangs-ID-er gjennom dagen.

Bruk **Statusmelding** som tekst på dashbordet eller i en automasjon. Hvis **Les opp status** allerede er satt opp, kan automasjonen utføre handlingen **Knapp: Trykk** på **Les opp status**. Eksempel på en regel i automasjonseditoren er å utløse når **Forsinkelse - endring** går under `-2` og kreve at **Forsinkelse** har attributtet `minutter_til_ankomst` under `5`. Hvis du vil begrense ordlyden til én opplesing per avgang, kan automasjonen lagre og sammenligne attributtet `avgang_id` med en teksthjelper. Du kan også bruke knappen manuelt.

**Hentet fra Entur** er tidspunktet Home Assistant mottok avgangene. **Foregående stopp passert** er den siste faktiske ankomsten eller avgangen Entur har rapportert ved et tidligere stopp for kjøretøyet.

**Versjon** viser installert Entur sanntid-versjon. **Vis kjøretøy på kart** åpner siste rapporterte GPS-punkt for den valgte avgangen. **Posisjon rapportert** viser tidspunktet Entur oppga for GPS-punktet. Sensorene er ukjente når avgangen mangler posisjon.

## Data

Integrasjonen sjekker Entur per oppføring omtrent hvert 15. minutt når det er over én time igjen, hvert femte minutt fra 20 til 60 minutter og hvert minutt under 20 minutter. Under fem minutter sjekker den hvert 30. sekund når sanntid finnes. Intervallene kan forkortes ved overgangen til en ny tidsgrense. Den følger den tidligste forventede ankomsten blant valgte forbindelser. Ved manglende sanntid brukes rutetid, mens forsinkelsen blir ukjent. Linjevalg tilbys fra avganger Entur finner i løpet av de neste sju dagene. Faktiske passeringer for tidligere stopp avhenger av hva transportselskapet leverer til Entur.

Inneholder data under [Norsk lisens for offentlige data (NLOD)](https://data.norge.no/nlod/no/2.0) tilgjengeliggjort av [Entur AS](https://developer.entur.no/apis/open). Integrasjonen filtrerer avganger og beregner forsinkelse og trend fra dataene.
