# Dataset foundation and source provenance

## Component and storage boundaries

The ML src package is a separate Python 3.12 uv project. Parquet and JSON
manifests provide a local file-based catalogue of versions. PostgreSQL
continues to own transactional data. The ML package has no operational
database client, dataset registry or dependency on the backend environment.
See the [setup and executable fixture](../../ml/README.md).

Each dataset path is {stage}/{source_id}/{dataset_id}/{version} under the
explicit root, with WASTEWISE_DATA_ROOT as fallback. Relative roots resolve
from the current directory. Source, dataset and raw release identifiers use
1–63 lowercase ASCII letters, digits or hyphens, beginning and ending with a
letter or digit. Versions use v followed by 1–62 digits with a nonzero first
digit. This makes generated paths independent of filesystem case behavior.
Manifest artifact paths use forward slashes with portable components of at
most 255 UTF-8 bytes. Absolute paths, empty components, traversal, device
names, backslashes, drive names and UNC paths, control characters and
trailing dots or spaces are rejected. Case-fold-equivalent raw artifact
paths cannot occur in one manifest. Links or junctions resolving outside
their approved root are rejected.

- **raw/{source_id}/{release_id}/** holds the unmodified files from one release.
- **interim/{source_id}/{dataset_id}/{version}/** holds canonical observations,
  manifest.json, quality.json and contiguous part-00000.parquet onwards.
- **processed/** reserves the same structure for future derived datasets.
- **.staging/{run_id}/** holds an unpublished build.
- **.locks/{stage}/{source_id}/{dataset_id}/{version}/owner.json** records the
  co-operating publisher's claim and local recovery information.

The dataset version identifies an immutable publication. A data schema
version identifies the row contract. A manifest version identifies the JSON
contract. The run UUID identifies one execution. Different versions can
overlap in both observation dates and logical keys, and should be selected
explicitly when creating a downstream dataset.

## Source and daily sales semantics

| Source type | V1 observation type | Meaning |
| --- | --- | --- |
| operational | transaction_derived_daily_sales | Daily quantities from scoped WasteWise transactions |
| external | observed_daily_sales | Daily quantities reported by a retail source |
| synthetic | simulated_daily_sales | Generated sales from an original fixture or future simulator |

A dataset has one observation-origin namespace. Its upstream references
record origin identity, complete immutable version, fingerprint and a role
(observations, parameters or reference). Multiple references can point to
different sources. Simulated quantities retain synthetic origin even if
external observations parameterize the generator. Source store and product
IDs are never mapped to operational entities by this component. References
record lineage. V1 validates their structure and identity and does not
recursively open upstream datasets.

V1 implements the daily_sales Arrow schema below. The manifest supplies
source, dataset, version, observation type, and the source calendar or local
business-date policy. Readers must preserve that context when combining data.

| Ordered field | Arrow type | Rules |
| --- | --- | --- |
| source_store_id | string, non-null | Opaque UTF-8, 1–256 bytes, no control characters or whitespace-only values |
| source_product_id | string, non-null | Same; case, leading zeros and Unicode code points are preserved |
| observation_date | date32, non-null | ISO calendar input YYYY-MM-DD, with dates in years 0001–9999 |
| sales_quantity | decimal128(20,3), nullable | Nonnegative finite exact quantities within 17 integral and 3 fractional positions. Each, pack and box require whole values. |
| quantity_unit | string, non-null | each, pack, box, g, kg, ml, l. A series has one consistent unit within a version. |
| observation_status | string, non-null | recorded requires quantity, including zero. unavailable requires null. |

The unique key inside a version is (source_store_id, source_product_id,
observation_date). Include the source namespace across datasets. Records
are ordered by the two identifier strings in Unicode code point order
and then by date. An absent row differs from an explicit unavailable record,
and both differ from recorded zero. Arrow decimal is a storage contract;
model inputs may later use an explicit conversion. Price, promotions,
calendar features, hierarchy, stocks, acquisition cost, shelf life and waste
use separate source-specific or derived contracts when needed.

## Manifest v1 and fingerprints

A manifest has these exact top-level field groups.

| Fields | Meaning |
| --- | --- |
| manifest_version, data_schema, data_schema_version | Supported contracts, currently 1, daily_sales, 1 |
| recipe | Dataset identity, source metadata, raw_files, upstream, transformation, usage |
| run_id, created_at, git_commit, git_dirty | Canonical non-nil UUID, UTC timestamp ending in Z, optional Git revision and working-tree state |
| parts, quality | Ordered parts with per-file row counts, and the quality report. Each file descriptor records relative path, byte size, SHA-256. |
| row_count, date_min, date_max, limitations | Total positive row count, inclusive represented-date coverage, known limitations |
| recipe_sha256, logical_sha256, fingerprint | Recipe, canonical logical content, and combined publication fingerprints |

The source records type, observation type, description, optional HTTPS location,
release identifier and date policy. The transformation records version, config,
implementation digest and ML lockfile digest. Usage records redistribution
status (undetermined, prohibited or permitted), terms URL and revision, and
notes. A permitted declaration needs a terms URL and revision. Review
upstream restrictions before assigning a derivative's status. The caller
must keep paths, notes and config free from private data and credentials.
URLs allow no user info, query string, fragments or signed links.

The parser rejects unexpected or absent fields, unsupported versions, duplicate
JSON keys at any nesting level, booleans in integer fields, floating point
and non-finite JSON values. Numeric configuration uses signed 64-bit integers
or explicit decimal strings. UTF-8 JSON uses sorted keys, compact separators,
unchanged Unicode strings and no platform-dependent formatting.

1. **Artifact digest.** SHA-256 of the bytes in 1 MiB chunks. The file size is
   measured in the same read. Source and output files use this contract.
2. **Recipe digest.** Hash canonical JSON with the recipe format tag, complete
   dataset identity, schema, source and observation type, source release and
   date policy, path-sorted raw file descriptors, upstream references sorted
   by identity, role and fingerprint, transformation version and config,
   implementation and lock digests, and structured usage restrictions.
   Implementation digests use a sorted list of relative transformation file
   names, sizes and SHA-256 values. Include all files that affect output.
   Source description and location, usage notes, execution timestamp,
   run UUID, machine paths and descriptive Git metadata are excluded.
3. **Logical digest.** SHA-256 over a canonical JSON schema header and one
   canonical JSON array per logical row, framed by a final LF for each line.
   Quantities are fixed-scale strings, dates ISO, and missing quantities
   JSON null. This digest is shared by equivalent rows across dataset
   identities, releases and versions. Compression, row groups, part and
   validation batch boundaries do not affect it.
4. **Publication fingerprint.** Hash canonical JSON containing a publication
   format tag, recipe digest and logical digest. Artifact SHA-256 values for
   outputs live in the manifest and are independently verified.

Matching recipe and logical values give the same publication fingerprint.
Matching logical values can have different Parquet bytes or recipes.
Physical writer settings can affect the recipe when explicitly made part of
the transformation config. These checks verify integrity. Authentication of
a maliciously replaced manifest and files requires a trusted distribution
mechanism outside this scope.

## Validation and quality

The reader verifies raw files recorded in the recipe, exact Arrow fields and
actual values, every part's size, digest and row count, logical digest,
manifest coverage and the recomputed quality report. It rejects missing
artifacts and unexpected files. It opens only resolved published versions.
The writer and verifier process batches incrementally. The default validation
batch and write row group are 65,536 rows. Write eight groups per part,
with Zstandard compression and dictionary encoding for identifiers, units
and statuses. Snappy and uncompressed layouts are supported. The validator
retains the previous logical key and current batch, plus artifact and quality
summaries, and rejects duplicates and order or unit violations across
batches and files. An unsorted input fails validation before it can be used.

Quality v1 records row and fatal issue counts, warning codes, represented
date coverage, recorded zeros, unavailable rows, internal gap days, and
up to ten file and row locations per issue. Invalid candidates and empty
datasets fail publication. Zero and unavailable observations are legitimate.
An internal gap is the number of date positions strictly between two
successive represented dates of the same series. An explicit unavailable
row is represented. Dates before the first or after the last represented
date are outside its coverage. Missing observations relative to an expected
calendar require a separate contract and are deferred. Reports never infer
that an item existed for the whole dataset. A failing run can return
diagnostics through DatasetInvalid. The publisher does not repair, impute
or discard defective records into a published version.

Post-MVP milestone 7.2.2 will measure peak memory, staging disk, projection and filter
benefits, row group sizing and partition counts on representative M5 inputs.
Use bounded sorting and coarse partitions if needed, preserving globally
ordered parts. Avoid file-per-series layouts.

## Publication, contention and recovery

A run creates its own stage, writes and closes artifacts, verifies the
contents, then acquires the version claim using an exclusive mkdir.
A second writer gets PublicationBusy immediately. While holding the claim,
the first writer verifies any existing version. It reuses a valid version
with the same fingerprint and rejects an invalid or conflicting version.
If absent, it renames its closed, validated stage into the final location.
Ordinary failures release the current claim and remove only that run's
stage. A Windows open-handle error can block rename. Close the handle and
retry with a fresh candidate. Existing valid versions remain accessible.

For interrupted runs, compare owner.json and the run ID with the stage and
final version. Confirm through the operator or job supervisor that the
writer is stopped and that no writer can resume before removing that claim
or staging directory. An invalid existing final version blocks reuse.
Preserve it for investigation and publish under a new version, or restore
the original verified bytes under controlled maintenance. Claims are never
stolen automatically based on time or process ID. Retrying after a completed
rename reuses the verified version once the claim is cleared.

The trust boundary is a local filesystem with cooperating processes. The
stage and destination must share a filesystem. Network shares, power-loss
durability and hostile concurrent filesystem mutation are outside the guarantee.

## Licensing and future use

Acquire M5 only through an authorized channel after reviewing current
competition terms. Current terms and redistribution rights remain unverified. The expected inputs are sales_train_validation.csv,
sales_train_evaluation.csv, calendar.csv and sell_prices.csv. Record the
publisher release and chosen history cutoff. Historical sales releases can
overlap. Check that overlap before consolidation. Store raw and derived data
locally and use credential-free metadata. Public accessibility is separate
from redistribution permission. Only original fixture data ships with the
repository. [Kaggle data](https://www.kaggle.com/competitions/m5-forecasting-accuracy/data) ·
[Competition rules](https://www.kaggle.com/competitions/m5-forecasting-accuracy/rules)

Observed sales can understate unconstrained demand when stockouts censor
sales. Missing observations differ from recorded zero, and missing prices
differ from zero prices. Expiry alone supplies no waste label. Missing
waste records and remaining stock can indicate incomplete outcomes.
Operator reasons describe observations. External sales data cannot establish
batch-level waste outcomes. Synthetic labels remain synthetic. Preserve
cost provenance and current versus historical catalogue attributes.

Forecasting needs temporal validation and features available at the prediction
instant. Price and calendar features need explicit availability assumptions.
Later observations must stay out of earlier features. A future operational
export must use least-privilege, tenant-scoped reads and document its time
and snapshot policy. Exclude personal information by default and keep
tenant-aware source identifiers. Published external and simulated data
stay outside operational tables and live analytics.
