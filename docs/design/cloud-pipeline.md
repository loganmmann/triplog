# Cloud pipeline design

Status: proposed, not built. Prices and limits were checked on 2026-12-23. The pipeline itself is not built yet. A test on 2026-12-23 set up a private S3 bucket, a $1 budget alert, and read-only Databricks access to the bucket. Checks on 2026-12-24 confirmed writes to `handoff/`, access from a scheduled job, and `GEOMETRY` support.

TripLog runs on one Windows PC today. This design moves the hourly pull to AWS, moves the data models to Databricks, and puts the map on a public site that updates every hour.

The main choices are:

- One Lambda function makes every Unsplash request and owns the request budget.
- Amazon S3 keeps every raw response. If Databricks loses its data, the tables can be rebuilt from S3 without a new request.
- Databricks reads S3 through a Unity Catalog external location. A test on 2026-12-23 confirmed that this works.
- The pull uses all 50 Unsplash requests an hour, based on the `X-Ratelimit-Remaining` response header.
- The pull leaves a city after 3 search pages in a row with no usable photo.
- The site uses loganmann.com, which hosts an Adobe Portfolio site today.
- The Windows task stays on until 7 days of replayed data match.

## How it works today

One command, `python -m triplog.hourly`, does the whole job. `scheduler/run_hourly.ps1` starts it every hour.

1. The run takes a lock file, then counts the last hour's requests in `ops.api_requests`. The limit is 45 of Unsplash's 50. A separate change to the PC version raises that limit to 50. The cloud design also uses 50.
2. It looks up the details of every pending photo, oldest first.
3. When no photo is pending, it searches the next page of the first city in `pull_order` that still needs photos. It skips cities that are `paused` or `exhausted`.
4. `src/triplog/validate.py` assigns each photo to a city by its coordinates. `src/triplog/spots.py` groups locations within 50 m. Both run after each detail lookup and again at the end of the run.
5. `web-shaded/export_shaded_data.py` writes `data/shaded.json` and `data/city_boundaries.geojson`. Nothing in the repository schedules this script.

Migration `0004_add_eleven_cities.sql` is on `main`. It added 11 cities as `paused`, with pull order 4 to 14. A separate script starts them. The cloud version must keep that rule.

### Three gaps to close first

The repository had three gaps that blocked the move. All three are closed:

- **Photo tags.** Migration 0003 and the tagging code add the tag columns that `export_shaded_data.py` needs.
- **The boundary file.** A builder in the repository creates `city_boundaries.geojson`.
- **City names.** `data/cities.json` holds the city list, and `src/triplog/places.py` and `src/triplog/boundaries.py` read it. Lambda and Databricks can use the same file.

## Target design

```mermaid
flowchart LR
	unsplash[Unsplash API] --> pull
	nominatim[Nominatim] --> pull
	sched[EventBridge Scheduler, hourly] --> pull[Lambda: triplog-pull]
	pull --> raw[(S3 data bucket: raw and state)]
	raw --> job[Databricks job: dbt]
	job --> handoff[(S3 data bucket: handoff)]
	handoff --> pub[Lambda: triplog-publish]
	handoff -. city feedback .-> pull
	pub --> site[(S3 site bucket)]
	site --> cf[CloudFront] --> browser[Browser]
	images[images.unsplash.com] --> browser
```

A normal hour looks like this. The minutes are a starting plan, not measurements.

| Minute | Step |
| --- | --- |
| 0 | EventBridge Scheduler starts `triplog-pull`. |
| 0 to 10 | Lambda makes up to 50 requests and writes each response to S3. |
| 15 | The Databricks job loads new files, runs dbt, and writes the map files to `handoff/`. |
| About 25 | `triplog-publish` checks the files and copies them to the site bucket. |
| About 30 | Visitors get the new map data. |

This design adds one part to the base design: a second small Lambda function, `triplog-publish`. It has two jobs. It stops a broken file from reaching the site, and it sets the `Cache-Control` header that CloudFront needs. It also means Databricks never gets write access to the public site.

### The two buckets

| Bucket | Prefix | Contents | Written by |
| --- | --- | --- | --- |
| `triplog-data-<account-id>` | `raw/` | One JSON object per API response, never changed | `triplog-pull` |
| `triplog-data-<account-id>` | `state/` | The request ledger, pull state, and run lock | `triplog-pull` |
| `triplog-data-<account-id>` | `handoff/` | Map files and `city_feedback.json` | Databricks |
| `triplog-site-<account-id>` | root and `triplog/` | The website at the root; the map's HTML, JavaScript, and `data/` under `triplog/` | Site deploy and `triplog-publish` |

Both buckets block public access. Visitors reach the site only through CloudFront.

## 1. Components and costs

The estimates assume 730 hourly runs a month, all at the full 50 requests. That is the most expensive case. When every active city is finished, the pull makes no Unsplash request and most of the S3 cost stops.

| Component | What it does | Free limit | Estimated use | Estimated cost a month |
| --- | --- | --- | --- | --- |
| [EventBridge Scheduler](https://aws.amazon.com/eventbridge/pricing/) | Starts the pull | 14,000,000 invocations a month | 730 | $0 |
| [Lambda](https://aws.amazon.com/lambda/pricing/) | Pulls photos and publishes files | 1,000,000 requests and 400,000 GB-seconds a month | About 1,500 requests and 115,000 GB-seconds | $0 |
| [S3](https://aws.amazon.com/s3/pricing/) | Stores raw data, state, and the site | None assumed after credits end | About 45,000 writes and 0.3 GB of new raw data | About $0.27 |
| [CloudFront](https://aws.amazon.com/cloudfront/faqs/) | Serves the site over HTTPS | 1 TB out and 10,000,000 requests a month | Far below the limit | $0 |
| [Parameter Store](https://aws.amazon.com/systems-manager/pricing/) | Holds the Unsplash key | Standard parameters have no charge | 1 or 2 parameters | $0 |
| [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) | Logs and failure alarms | 5 GB of logs and 10 alarms a month | Far below the limit | $0 |
| [AWS Budgets](https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/) | Sends a cost alert | Budget alerts are free | 1 budget | $0 |
| [Databricks Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) | Runs dbt and stores the tables | No charge, with a usage quota | 24 short job runs a day | $0 |

**How the Lambda estimate works.** The pull uses 256 MB and may wait up to 10 minutes for request slots. That gives 730 x 600 seconds x 0.25 GB, or 109,500 GB-seconds. Publishing adds about 5,500.

**How the S3 estimate works.** The rates are for Ohio (`us-east-2`) from the [AWS price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/us-east-2/index.csv): $0.005 per 1,000 writes, $0.0004 per 1,000 reads, and $0.023 per GB a month.

- Raw responses take 50 x 730, or 36,500 writes. That is about $0.18.
- State, handoff, and site files take about 8,000 writes. That is about $0.04.
- Reads, file listings, and storage add about $0.03 to $0.05 at first. Storage grows by less than 1 cent a month.
- The total is $0.18 + $0.04 + $0.03 to $0.05, or about $0.25 to $0.27. At the old limit of 45, raw responses took 32,850 writes, or about $0.16.

This is above "a few cents" while the pull runs at full speed. It falls to a few cents after the active cities finish. One file per run would cut the writes to about 730, but a crash could then lose up to 50 paid-for requests. Keep one file per response.

### The AWS account plan matters

AWS changed its free tier in July 2025. A new customer gets $100 in credits and can [earn up to $100 more](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html). There are two account plans:

- **Free plan.** You pay nothing. The account closes after 6 months or when the credits run out, whichever is first. You then have 90 days to upgrade before AWS deletes the content.
- **Paid plan.** You get the same credits, and the account stays open. You pay for use above the credits and the always-free limits.

Decided on 2026-12-23: the project uses the Paid plan. The project uses a standalone AWS account with advanced features, and that account is not in an AWS Organization. The first test account came from the new sign-up experience and belonged to an organization. That organization's AWS-managed policy blocked Databricks from reading S3. Section 2 describes the test.

CloudFront also has a [flat-rate Free plan](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html) at $0 with no overage charges and 5 GB of S3 storage credits. It allows 1 million requests and 100 GB a month. AWS says an account that is "using AWS Free Tier" is not eligible. The account is on the Paid plan, so the flat-rate plan is an option. Check its terms before you choose it.

### Databricks Free Edition limits

The [limitations page](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) sets these rules:

- Compute is serverless only, with one `2X-Small` SQL warehouse and at most 5 job tasks at the same time.
- If the account goes over its quota, compute stops for the rest of the day. In extreme cases, it stops for the rest of the month. The data stays.
- The page does not publish the quota as a number. Nobody can confirm from the docs that 24 job runs a day fit. The checks on 2026-12-24 did not settle this either, so it is still unconfirmed.
- There is no support or service-level agreement, and commercial use is not allowed.
- Databricks may delete an account that is inactive for a long time.

These limits are why S3 holds the lasting copy. If the job hits its quota, the pull still collects photos, and the site keeps its last good map. If hourly runs use too much quota, run the job every 3 hours.

## 2. Databricks reads S3 directly

**Confirmed on 2026-12-23.** Databricks Free Edition read a test file from a private S3 bucket through a Unity Catalog external location.

### The first account blocked the test

The first test ran in an AWS account made through the new sign-up experience. That account belonged to an AWS Organization with an AWS-managed resource control policy. Databricks validation failed there with 403 PERMISSION_DENIED. The likely cause is that policy, which denies S3 and STS access from principals outside the organization.

A standalone AWS account with advanced features was then created. It is on the Paid plan, and it belongs to no organization. The direct route worked in that account on the first try.

### The working setup

The test used these parts, with placeholder names:

- A private bucket, `triplog-data-<account-id>-use2`, in `us-east-2`. All four Block Public Access settings are on. The bucket uses SSE-S3 encryption and BucketOwnerEnforced object ownership, and it has no bucket policy.
- An IAM role that can read only that bucket. It allows `s3:GetObject`, `s3:ListBucket`, and `s3:GetBucketLocation`, and it lets the role assume itself. Its trust policy names the Databricks Unity Catalog master role and the external ID from the storage credential.
- A read-only Unity Catalog storage credential for that role. Validation passed READ, LIST, and PATH_EXISTS.
- A read-only external location on the bucket.

A SQL `LIST` of the external location, run through a SQL warehouse, returned the test file. The Databricks workspace is in `us-east-2`, the same region as the bucket. The account also has a $1 monthly budget alert.

The setup needs no AWS key in Databricks and no Databricks token in AWS.

Two points matter for the build:

- When you create the role, wait about 20 to 30 seconds after the role exists before you add the self-assume principal. Adding it in the same step as the role was rejected with "Invalid principal".
- The external location had Databricks-managed file events turned on. AWS showed no SQS queue and no bucket notifications.

### What the later checks covered

The read test on 2026-12-23 left four checks open. Checks on 2026-12-24 ran in the standalone AWS account in `us-east-2` and in Databricks Free Edition. Three of those checks passed, and one is still open.

- **A write to `handoff/` passed.** A new IAM role allows `s3:GetObject`, `s3:PutObject`, and `s3:DeleteObject` only on `handoff/*`. The role allows `s3:ListBucket` only when the prefix is `handoff`. Databricks connected to the role through a read-write storage credential, a read-write external location on `s3://<bucket>/handoff`, and an external volume on that location. The credential passed READ, LIST, WRITE, and DELETE validation. A SQL statement on the serverless warehouse wrote a small Delta table under `handoff/` and read it back. A write to `test/` was refused with "PERMISSION_DENIED: User cannot write to a read-only external location". That refusal comes from the read-only test location. An IAM policy simulation showed that the new role is denied outside `handoff/`. The earlier read-only role, credential, and location were not changed.
- **A scheduled job passed.** A serverless notebook job read `test/`, wrote a JSON file to `handoff/`, and read it back. Its write to `test/` was refused. Both a run started by hand and a run started by the job's schedule succeeded. The schedule was paused afterwards. The job runs as the workspace user who owns it, not as a service principal. Scheduled runs therefore use that user's Unity Catalog permissions.
- **`GEOMETRY` passed** on the serverless SQL warehouse (DBSQL 2026.49) and on serverless job compute (runtime 19.x). Section 3 lists what worked.
- **GitHub access is still open.** Whether Free Edition can reach the public GitHub repository was not tested. Section 3 covers this too.

Step 2 also checked the job quota. The "Databricks Free Edition limits" part of section 1 has that result. The daily quota number is still open.

### If direct access breaks

If direct access stops working later, Lambda can move the files instead. It would upload each response to a Databricks volume with the [Files API](https://docs.databricks.com/api/workspace/files/upload), and it would download the map files the same way. That route needs a Databricks token in AWS. Section 6 covers the token. It has not been tested.

## 3. Schema and dbt models on Databricks

### What dbt does today

The dbt project is thin. `core_photos.sql`, `map_photos.sql`, and `city_progress.sql` select from tables and views that already exist. The real logic is in two other places:

- The SQL views in `migrations/0002_v3_1_schema.sql`, such as `core.photo_render_status` and `core.map_photos`.
- The Python in `validate.py`, `spots.py`, `places.py`, and `ingest.py`.

Moving to Databricks means that this logic becomes dbt models. That is the largest piece of work in this design.

### What stays the same

- The three schemas, `raw`, `core`, and `ops`, and their table names.
- The rules in `docs/decisions.md`: coordinates decide the city, 100 rendered photos per city, 10 per spot, and a 50 m spot radius.
- One row per photo, keyed by `photo_id`.
- No foreign keys inside `core`. dbt tests already check those links.
- The shape of `shaded.json`, so `web-shaded/js/app.js` does not change.

### What changes

| Topic | DuckDB today | Databricks |
| --- | --- | --- |
| Names | `core.photos` | `triplog.core.photos`. Unity Catalog adds a catalog level. |
| Storage | One `triplog.duckdb` file | Managed Delta tables |
| Keys | Primary keys and unique rules are enforced | [Primary, foreign, and unique keys are not enforced](https://docs.databricks.com/aws/en/tables/constraints). dbt `unique` tests must do it. |
| Checks | `CHECK` is enforced | `CHECK` is enforced on Delta tables |
| Row numbers | Sequences, such as `core.seq_spot` | Keys built from the data, such as `location_key` |
| Indexes | RTREE and ordinary indexes | None. The tables are small. |
| JSON | `json` type | `STRING` for the untouched body, parsed in staging models |
| Writes | Row-by-row Python updates | `MERGE` in dbt incremental models |

If Free Edition does not allow a `triplog` catalog, use the workspace's default catalog. Set the name once, as a dbt variable.

dbt joins the default schema and the custom schema into one name, such as `dev_core`. Override [`generate_schema_name`](https://docs.getdbt.com/docs/build/custom-schemas) so that production uses `core` and not a joined name.

### SQL that needs a rewrite

| DuckDB | Databricks | Used in |
| --- | --- | --- |
| `select * exclude (a)` | `select * except (a)` | `photos_classified.sql`, `photos_with_location.sql` |
| `select * replace (...)` | Name the columns | `stg_unsplash_photos.sql` |
| `starts_with(a, b)` | `startswith(a, b)` | `core_photos.sql`, `map_photos.sql`, `stg_api_responses.sql` |
| `list_filter`, `list_transform` | `filter`, `transform` | `photos_classified.sql` |
| `strip_accents` | No direct match. Keep it in Python. | `photos_classified.sql` |
| `ST_Distance_Sphere` | `st_distancesphere` | `spots.py` |

`qualify` and `count(...) filter (where ...)` work in both.

Three models, `stg_unsplash_photos`, `photos_with_location`, and `photos_classified`, belong to the earlier Kyoto pipeline. They read `raw.unsplash_photos`, which the current tables do not use. Leave those three models behind.

### Geometry

Databricks has the spatial functions that TripLog needs, and `GEOMETRY` support is [generally available](https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-st-geospatial-functions-alpha). The [`GEOMETRY` type](https://docs.databricks.com/aws/en/sql/language-manual/data-types/geometry-type) works in Databricks SQL and in Databricks Runtime 17.1 or later. The Free Edition page does not list it as unsupported. A check on 2026-12-24 confirmed it on the serverless SQL warehouse (DBSQL 2026.49) and on serverless job compute (runtime 19.x).

- Store boundaries as `GEOMETRY(4326)`. A `GEOMETRY(ANY)` column cannot be saved in a table.
- The 2026-12-24 check ran these on both compute types: `ST_GeomFromText`, `ST_GeomFromGeoJSON`, `ST_Contains`, `ST_Intersects`, `ST_Covers`, `ST_DistanceSphere`, a WKB round trip, and `GEOGRAPHY`. The check also created, wrote, and read a Delta table with a `GEOMETRY(4326)` column on both.
- Pass SRID 4326 explicitly. `ST_GeomFromText` without it returns `geometry(0)`.
- Move them as WKB, a standard binary format. DuckDB writes it with `ST_AsWKB`, and Databricks reads it with [`st_geomfromwkb`](https://docs.databricks.com/aws/en/sql/language-manual/functions/st_geomfromwkb).
- Keep the city check as `st_covers(boundary, st_point(longitude, latitude, 4326))`. Longitude goes first, as it does today.
- Do not use H3. H3 divides the map into hexagons, so points near a city edge could land in the wrong city. TripLog has 14 boundaries and does not need that speed.

DuckDB and Databricks may use a slightly different Earth radius for sphere distance. A pair of points almost exactly 50 m apart could change groups. Load the existing spots with their fixed anchors, and compare any difference by hand.

### The new model layout

| Layer | Models | Replaces |
| --- | --- | --- |
| Staging | `stg_api_responses`, `stg_photo_details`, `stg_search_results` | `ingest.py` |
| Core | `photo_places` (Python), `photos`, `locations`, `spots` (Python), `photo_tags` | `places.py`, `validate.py`, `spots.py`, and the tagging code |
| Serving | `photo_render_status`, `map_photos`, `city_progress`, `page_yield`, `map_export` | The views in migration 0002 and `export_shaded_data.py` |

Two models stay in Python because SQL suits them badly. `photo_places` cleans accents and Japanese text. `spots` depends on order, because each location joins an existing spot or starts a new one. dbt supports [Python models](https://docs.getdbt.com/docs/build/python-models), and dbt-databricks can run them on [serverless compute](https://docs.getdbt.com/reference/resource-configs/databricks-configs).

Two orderings must survive the move. `first_seen_at` decides which photos render. `created_at` decides which location starts a spot.

### DuckDB stays for local work

Keep DuckDB as the `dev` target in `dbt/profiles.yml`, and add a `prod` target for Databricks. Small macros choose the right function name for each target. A change can then be tested on a laptop with no Databricks quota.

There are two limits. The `dev` target should use a small test database, never the live file. A pass on DuckDB does not prove a pass on Databricks, so run `dbt build` against a `dev` catalog schema before each release.

In production, the job's [dbt task](https://docs.databricks.com/aws/en/jobs/dbt) runs the SQL on the one SQL warehouse. Databricks gives the task its own access token. The task can take the dbt project from Git or from a workspace folder. Before the build, check that Free Edition can reach the public GitHub repository. If it cannot, copy the project to a workspace folder on each release.

## 4. State, duplicates, and the request budget

### Who owns what

Each piece of state has one writer.

| State | Today | Cloud home | Only writer |
| --- | --- | --- | --- |
| Request ledger and last rate-limit header | `ops.api_requests` | `state/request_ledger.json` and `state/rate_limit.json` | `triplog-pull` |
| Next page, city state, and pending lookups | `ops.city_pull_state`, `core.photos` | `state/pull_state.json` | `triplog-pull` |
| Run lock | `<database>.pull.lock` | `state/run.lock` | `triplog-pull` |
| Raw responses | `raw.api_responses` | `raw/` in S3, copied to a Delta table | `triplog-pull` |
| Place-name answers | `ops.geocode_cache` | `raw/nominatim/` | `triplog-pull` |
| City, spot, and render results | `core` tables and views | Delta tables | Databricks |
| Rendered count and usable photos per page | `ops.city_progress` | `handoff/city_feedback.json` | Databricks |

A person starts a paused city with a small command that changes `pull_state.json` while it holds the run lock. That command replaces the script that starts paused cities today.

The pull reads the feedback file at the start of each run. The file is usually one hour old. A city can therefore collect about one extra hour of photos after it reaches 100. The render limit hides the extras, and nothing is lost.

Nominatim calls move to Lambda, because Databricks may not reach that site. The [Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/) allows at most 1 request a second and requires an identifying User-Agent. The current code follows both rules.

### The request budget

Unsplash allows [50 requests an hour in demo mode](https://unsplash.com/documentation#rate-limiting). The cloud pull uses all 50. The PC uses 45 today, and a separate change to the PC version raises it to 50. There is no required gap between requests.

The same Unsplash page says that every response carries the current rate-limit status in two headers, `X-Ratelimit-Limit` and `X-Ratelimit-Remaining`. The run bases its budget on `X-Ratelimit-Remaining`, because that header counts every request made with the key. The S3 ledger is the fallback.

1. Before its first request, the run reads `state/rate_limit.json`, which holds the last `X-Ratelimit-Remaining` value and the time that it was seen. It can make at most that many requests. If the file is missing, older than an hour, or was saved after a response with no header, the run uses the ledger instead.
2. The ledger counts the requests in the last rolling hour. The fallback budget is 50 minus that count, capped at 50. The reservation below is part of the ledger count.
3. The run reserves its budget in `request_ledger.json` with an [S3 conditional write](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html). If another run changed the file first, S3 refuses the write, and the run reads the file again.
4. After every response, the run saves the header value and checks two limits. It stops when the header reaches 0. It also stops when it has made as many requests as its starting budget allowed. The second limit matters if the hourly window resets during the run, because the header can then jump back up.
5. The run also stops on a 403 or 429 response. It never repeats a failed request in the same run.
6. If a response has no rate-limit header, the run switches to the ledger for the rest of the run.
7. At the end, the run replaces the reservation with the real request times and saves the last header value.
8. If the run crashes, the unused reserved slots still count as spent until they are an hour old. The mistake is always on the safe side.

An hourly schedule has one timing problem. If a run starts a few seconds early, the last run's requests may still count, and the header then shows few requests left. The run then waits for the window to reset, for at most 10 minutes. With no wait, it could skip most of the hour.

After cutover, no other process may use the same Unsplash key. The header shows requests made by another process, but it does not stop two processes from spending the same requests at the same moment.

**What 50 changes.** The pull makes 50 / 45 = 1.11 times as many requests an hour, so a backlog finishes in 45 / 50 = 90% of the time. A city that needs 1,000 requests takes 1,000 / 45 = 22.2 hours at 45, and 1,000 / 50 = 20 hours at 50. One hour of full budget grows from 45 to 50 requests, a gain of 5.

### Why a retry is safe

AWS can start the same run twice. [EventBridge Scheduler delivers at least once](https://docs.aws.amazon.com/scheduler/latest/UserGuide/what-is-scheduler.html), and [Lambda retries a failed asynchronous run](https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-error-handling.html) two more times by default. Set the Lambda retry count to 0. The next hour is the retry.

| Step | What makes a repeat safe |
| --- | --- |
| Start a run | The run ID is the [scheduled time](https://docs.aws.amazon.com/scheduler/latest/UserGuide/managing-schedule-context-attributes.html) that Scheduler passes in. A repeat has the same ID. |
| Save a response | The S3 key comes from the run ID and the photo or page. A repeat finds the object and skips that request. |
| Recover from a crash | Each run lists the last run's files and marks those photos as done before it asks for more. |
| Load raw files | [`COPY INTO`](https://docs.databricks.com/aws/en/ingestion/cloud-object-storage/copy-into/) skips files that it already loaded. |
| Update photos | [`MERGE`](https://docs.databricks.com/aws/en/delta/merge) on `photo_id`. The newest saved detail wins, and `first_seen_at` never changes. |
| Update discoveries | `MERGE` on `photo_id`, `city_id`, and `search_page`, the same rule as today. |
| Publish | The publisher writes the same content to the same key. |

The raw keys look like this:

```text
raw/dt=2026-12-23/run=20261223T200000Z/search_photos/naha/page=0027.json
raw/dt=2026-12-23/run=20261223T200000Z/photo_detail/<photo_id>.json
raw/nominatim/place_name/<sha256-of-normalized-name>.json
```

Each file wraps the unchanged response body with the request details, such as the status, the rate-limit headers, and the time. The Unsplash key is never in the file. The date folder lets the job list only recent days, which keeps the S3 listing cost low.

### Overlapping runs

Lambda has a setting called reserved concurrency. Set to 1, it stops two copies from running at once. A new AWS account may not allow it. [Lambda keeps 100 units unreserved](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html), and [new accounts start with a reduced limit](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html). If the setting is refused, ask AWS for a higher limit.

Do not rely on that setting alone. The `state/run.lock` file and the conditional ledger write must also stop a second run. Give the function a 14-minute limit and let the lock expire after 15 minutes. A crashed run then cannot block the next hour. On the Databricks side, set the job's maximum concurrent runs to 1.

## 5. A stop rule for cities like Naha

### What went wrong

Naha's first pages were good. Pages 1 and 2 had 28 usable photos each, and page 3 had 11. Pages 5 to 26 had about 2 usable photos in about 660 results. Unsplash's loose search returned photos from India, Nepal, and Pakistan.

Each page costs 1 search and up to 30 detail lookups. Those 22 pages used up to 682 requests. That is 682 / 45 = 15.2 hours of budget at 45 an hour, or 682 / 50 = 13.6 hours at 50. The current code leaves a city only when it reaches 100 photos or when the search runs out of pages. Naha met neither condition.

### The rule

**After 3 search pages in a row with no usable photo, mark the city `exhausted` and move to the next city.**

- A page counts as empty when every photo on it has a final result and none is `usable` for the searched city.
- A photo still waiting for a detail lookup or a Nominatim answer keeps the page open.
- One usable photo sets the count back to 0.
- The city keeps the photos it has. The map shows them.
- The rule never touches a `paused` city.
- A new `stop_reason` field records `no_usable_pages` or `no_more_pages`. Someone can then see why the city stopped and restart it.

### Why 3

This table shows the chance of an empty streak at different success rates. It is an estimate that treats each result as independent.

| Share of results that are usable | 1 empty page | 2 in a row | 3 in a row |
| --- | --- | --- | --- |
| 10% | 4.2% | 0.2% | 0.01% |
| 5% | 21% | 4.6% | 1.0% |
| 1% | 74% | 55% | 40% |
| 0.3%, Naha's late pages | 91% | 83% | 76% |

At 3 pages, a city that still yields 5% has only about a 1% chance of a false stop at any given point. With 2 pages, that chance is almost 5 times higher. A limit of 5 pages would cost up to 62 more requests per weak city, which is more than an hour of budget at 45 or at 50.

For Naha, the rule would have stopped at page 7 if pages 5 to 7 were empty. That costs 93 requests and saves about 589. The saving is 589 / 45 = 13.1 hours at 45 an hour, or 589 / 50 = 11.8 hours at 50. If the 2 good photos fell in the worst places, it would have stopped by page 13.

### Where the check runs

The check runs in `triplog-pull`, just before it chooses the next search page. dbt's `page_yield` model counts the usable photos on each page and sends the counts in `city_feedback.json`. The pull may fetch at most one page beyond the last judged page. The feedback delay can therefore waste one more page.

The same rule fits today's code. It would go in `_work` in `src/triplog/hourly.py`, before the `/search/photos` request. Decided on 2026-12-23. The rule goes into the PC version now, as a separate change, so that Naha is marked `exhausted` and the next waiting city starts. The cloud design keeps the same rule.

### Can the pull skip bad photos before the lookup?

It cannot filter on location. Unsplash search results have no location field. `docs/decisions.md` records this, and the saved Kyoto search confirms it: none of its 20 results has a `location` field. The location comes only from the detail lookup that the filter would avoid.

A weaker text check is possible. Search results do include `description`, `alt_description`, and `slug`. The check would defer a photo when that text names another country and does not name Japan or the city.

- A deferred photo gets no lookup and counts as not usable for the empty-page rule. It keeps its row, so a later run can look it up.
- Do not use the photographer's `user.location`. The saved Kyoto search includes photographers based in Kuala Lumpur, New York, and Moscow.
- Test the check on the stored Naha photos first. Turn it on only if it would have deferred none of the usable ones.

Build the 3-page rule first. It works without the text check. The text check only lowers the cost of a bad page.

## 6. Secrets, permissions, and the cost alert

### Where the Unsplash key goes

Use a Parameter Store `SecureString`.

| Option | Cost | Fit |
| --- | --- | --- |
| [Parameter Store](https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-advanced-parameters.html), standard tier | No additional charge | Encrypted, up to 4 KB, no automatic rotation |
| [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/) | $0.40 per secret a month, plus $0.05 per 10,000 calls | Adds automatic rotation, which an Unsplash key cannot use |

Encrypt the parameter with the AWS managed key `aws/ssm`. A key that you create yourself [costs $1 a month](https://aws.amazon.com/kms/pricing/). Lambda reads the parameter when it runs. The key never goes in code, in Git, in S3, in a log, or in a Lambda environment variable.

### Databricks tokens

The direct S3 path needs no Databricks token in AWS and no AWS key in Databricks.

The Files API route needs one credential, and only if direct access breaks. There are two choices:

1. **A service principal with an OAuth secret.** A service principal is an account for a program. A [workspace admin can create the secret](https://docs.databricks.com/aws/en/dev-tools/auth/oauth-m2m). Give it access to the two volumes and the one job only. Confirm that Free Edition allows this.
2. **A personal access token.** Use it only if the first choice fails. It acts as the Databricks account that created it. A new token [lasts at most one year](https://docs.databricks.com/aws/en/dev-tools/auth/pat), and it expires after 14 days if you set no lifetime. Set the lifetime and a calendar reminder.

### AWS permissions

Each part gets its own IAM role with only the access that it needs.

| Role | Allowed |
| --- | --- |
| `triplog-pull` | Write `raw/`. Read and write `state/`. Read `handoff/city_feedback.json`. List the data bucket. Read one parameter. Write its own logs. |
| `triplog-publish` | Read `handoff/`. Write `triplog/data/` in the site bucket. Write its own logs. |
| Amazon S3 | Invoke `triplog-publish` when `handoff/manifest.json` changes. |
| `triplog-scheduler` | Invoke `triplog-pull`. If the Files API route is used, also invoke `triplog-publish`. |
| `triplog-databricks` | Read `raw/`. Read, write, and delete in `handoff/`. List the data bucket. No access to `state/` or to the site bucket. |
| CloudFront | Read the site bucket through [origin access control](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html), from this one distribution only. |

This is the main part of the `triplog-pull` policy:

```json
{
	"Version": "2012-10-17",
	"Statement": [
		{
			"Effect": "Allow",
			"Action": ["s3:GetObject", "s3:PutObject"],
			"Resource": [
				"arn:aws:s3:::triplog-data-ACCOUNT_ID/raw/*",
				"arn:aws:s3:::triplog-data-ACCOUNT_ID/state/*"
			]
		},
		{
			"Effect": "Allow",
			"Action": "s3:DeleteObject",
			"Resource": "arn:aws:s3:::triplog-data-ACCOUNT_ID/state/run.lock"
		},
		{
			"Effect": "Allow",
			"Action": "s3:GetObject",
			"Resource": "arn:aws:s3:::triplog-data-ACCOUNT_ID/handoff/city_feedback.json"
		},
		{
			"Effect": "Allow",
			"Action": "s3:ListBucket",
			"Resource": "arn:aws:s3:::triplog-data-ACCOUNT_ID"
		},
		{
			"Effect": "Allow",
			"Action": "ssm:GetParameter",
			"Resource": "arn:aws:ssm:REGION:ACCOUNT_ID:parameter/triplog/unsplash-access-key"
		}
	]
}
```

The pull cannot delete a raw file. Turn on versioning for the data bucket, so that a mistaken overwrite can be undone. Expire old versions of `state/` and `handoff/` files after 7 days, because the pull rewrites them every hour.

Turn on multi-factor sign-in for the AWS root user, and do not use that user for daily work.

### The $1 alert

Create one monthly cost budget of $1 with email alerts at 50% and 100% of actual cost, and at 100% of forecast cost. Exclude credits from the budget. Otherwise the credits hide the real cost until they run out.

A budget sends an email. It does not stop the spending. [AWS updates the billing data at least once a day](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-best-practices.html), so the alert can arrive a day late.

Add two CloudWatch alarms. One reports a failed pull. The other reports that no map file was published for 3 hours.

## 7. Cutover from the PC

The PC and Lambda must not both spend the Unsplash budget. The side-by-side period therefore replays the PC's saved responses in the cloud and makes no new request.

### Phase 1: Replay for 7 days

The Windows task stays on and remains the only process that calls Unsplash.

1. Stop the Windows task for a moment, copy `triplog.duckdb`, and start the task again. Work only on the copy.
2. Export the copy's tables to Parquet. Convert each `GEOMETRY` column to WKB.
3. Load the tables into Databricks. Keep the existing spot anchors and `first_seen_at` values.
4. Each day, export the new rows of `raw.api_responses` from a fresh copy to `raw/`.
5. Run the Databricks job, and compare the results with the same copy.

These checks must pass every day for 7 days:

| Check | Pass |
| --- | --- |
| Rows in `raw.api_responses` | The same count per endpoint, and the same set of `body_sha256` values |
| Rows in `core.photos` | The same count and the same set of `photo_id` values |
| Photo results | The same `validation_status`, `rejection_reason`, and `assigned_city_id` for every photo |
| Locations | The same set of `location_key` values among the locations that a photo uses |
| Spots | The same photos grouped together. Ignore `spot_id`, because the numbering changes. |
| `ops.city_progress` | The same rendered count and target result per city |
| `shaded.json` | No difference after sorting the keys and rounding coordinates to 6 decimals |
| `city_boundaries.geojson` | The same city IDs and the same geometry |
| dbt tests | All pass on both targets |

Expect one kind of explainable difference. The PC validates after every lookup, but the cloud validates once per run. When a second photo arrives at the same point, the PC moves both photos to the city center and leaves the old location and its spot behind. The cloud may never create that spot, so a nearby photo could join a different group. Check each such case by hand and record it.

Save each day's comparison as a small report. If a check fails for any other reason, fix the cause and start the 7 days again.

### Phase 2: Switch the pull

1. Disable the task with `Disable-ScheduledTask -TaskName 'TripLog hourly pull'`.
2. Wait one full hour, so that the PC's requests leave the rolling window.
3. Run the replay and its checks one last time.
4. Build `state/pull_state.json` from the final copy. Every paused city must stay paused.
5. Run `triplog-pull` once by hand with a limit of 5 requests. Check the S3 files, the ledger, and the next page number.
6. Turn on the hourly schedule with the budget at 50.

### Phase 3: Watch for 7 days

Keep the PC's database and its disabled task unchanged. Each day, check that no rolling hour has more than 50 requests, that every dbt test passes, and that the site's data is less than 3 hours old. Check that no photo from the final PC copy is missing in Databricks.

### Phase 4: Retire the task

Remove the task with the steps in `scheduler/README.md`. Archive the final database file. Then update `README.md`, `docs/data-model.md`, and `docs/decisions.md` in a pull request.

### Rollback

Rollback is possible at any point before phase 4.

1. Disable the EventBridge schedule.
2. Wait one full hour, so that Lambda's requests leave the rolling window.
3. Import the cloud's raw responses into the PC database. `python -m triplog.backfill` already imports saved files, but it needs an adapter for the new file format. Write and test the adapter before phase 2.
4. Set each city's next page and state from `pull_state.json`.
5. Enable the Windows task again.

If only Databricks fails, do not roll back the pull. The raw files keep arriving in S3, and the site keeps its last good map.

If only the map data is bad, copy an earlier version of `shaded.json` over the current one. Keep the last 7 days of versions in the site bucket for this.

## 8. How the site loads data

`web-shaded/js/app.js` already fetches `data/shaded.json` and `data/city_boundaries.geojson` by relative path. Both files stay at the same relative paths under `/triplog/`, so the code works behind CloudFront with no change, as long as `/triplog` redirects to `/triplog/` (see Site addresses).

### Cache settings

`Cache-Control` tells browsers (`max-age`) and CloudFront (`s-maxage`) how long to keep a file.

| Files | `Cache-Control` | Why |
| --- | --- | --- |
| `triplog/data/shaded.json` | `public, max-age=60, s-maxage=300` | A new map appears within about 6 minutes. |
| `triplog/data/city_boundaries.geojson` | `public, max-age=3600, s-maxage=3600` | It changes only when a city is added. |
| HTML, CSS, and `js/` | `public, max-age=300, s-maxage=300` | File names do not change between releases. |
| `vendor/maplibre-gl-5.24.2/` | `public, max-age=31536000, immutable` | The version is in the folder name. |

Use CloudFront's managed policy [`CachingOptimized`](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-managed-cache-policies.html). It follows these headers. If a file has no header, it caches the file for 24 hours, and the hourly update would not show. `triplog-publish` must therefore set the header on every write.

This plan needs no invalidation, which is a request to clear CloudFront's copy. The first [1,000 invalidation paths a month](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PayingForInvalidation.html) are free, and one path an hour would use about 730. Save them for a bad release.

An open page does not refresh itself. A visitor sees new photos on the next page load. A timed refresh can come later.

### File sizes and traffic

The current local `shaded.json` is 275 KB for 3 cities with 100 photos each. With gzip, it is about 35 KB. At 14 full cities, it would be about 1.3 MB, or about 160 KB with gzip. The boundary file is 593 KB, or about 179 KB with gzip. CloudFront [compresses JSON](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/ServingCompressedFiles.html) when the policy allows it. Give the `.geojson` file the content type `application/json`, so that CloudFront compresses it too.

The whole `web-shaded` folder is about 1.2 MB, mostly the MapLibre library. If every visit downloaded all of it, 1 TB would still cover more than 100,000 visits a month.

### Publish checks

`triplog-publish` starts when Databricks writes `handoff/manifest.json`, which it writes last. S3 can [send the same event twice](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html), and a repeat is harmless. Before it copies the files, the function checks that:

- both files are valid JSON and match the hashes in the manifest
- every city in `core.cities` is present
- no city has more than 100 photos
- the total photo count did not fall by more than 10% since the last publish
- the manifest is newer than the one already published

If a check fails, the site keeps the old files, and the alarm sends an email.

### Unsplash rules

- **Images.** The Unsplash guidelines require [hotlinking](https://help.unsplash.com/en/articles/2511271-guideline-hotlinking-images). The browser must load each image from the URL that the API returned. Do not copy photos into S3. This also keeps image traffic off CloudFront, and image loads do not count against the API limit.
- **Credit.** Each photo needs [credit to the photographer and Unsplash](https://help.unsplash.com/en/articles/2511315-guideline-attribution), with links that carry `utm` parameters. `export_shaded_data.py` adds them now, and the `map_export` model must keep them.
- **Automated use.** The [API guidelines](https://help.unsplash.com/en/articles/2511245-unsplash-api-guidelines) say that the API is for "non-automated, high-quality, and authentic experiences". The [detail page](https://help.unsplash.com/en/articles/2511256-guideline-high-quality-authentic-experiences) lists data mining as something to avoid. An hourly pull may conflict with that rule. Decided on 2026-12-23: Unsplash will not be asked. The project is not fully automated, because the pull stops once the Japan cities are done.

### Site addresses

The home page, from the separate `loganmann-site` repository, is at `/`. The map is at `/triplog/`. Its files are stored under the `triplog/` prefix of the same S3 site bucket. CloudFront's [default root object](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/DefaultRootObject.html) covers only the root address. A CloudFront Function must redirect `/triplog` to `/triplog/` with a 301, keeping the query string, and rewrite `/triplog/` to `/triplog/index.html`, keeping the query string so that `/triplog/?embed` still works. A rewrite alone is not enough for `/triplog`: the map loads its CSS, scripts, and `data/` files by relative path, and those resolve only under `/triplog/`.

### loganmann.com

The site uses loganmann.com. The domain hosts an Adobe Portfolio site today. The switch replaces the Portfolio site at that address, which leaves open whether the Portfolio moves to a subdomain, such as `portfolio.loganmann.com`.

#### Certificate

Request a public certificate from AWS Certificate Manager (ACM) in US East (N. Virginia), `us-east-1`. CloudFront accepts a certificate for an alternate domain name only from that region. See [requirements for SSL/TLS certificates with CloudFront](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cnames-and-https-requirements.html).

- Put `loganmann.com` and `www.loganmann.com` on one certificate.
- Use [DNS validation](https://docs.aws.amazon.com/acm/latest/userguide/dns-validation.html). ACM gives one CNAME record for each name. Add those records wherever DNS for the domain is hosted today.
- Leave the validation records in place. ACM then [renews the certificate automatically](https://docs.aws.amazon.com/acm/latest/userguide/acm-bestpractices.html).
- A public ACM certificate has [no additional charge](https://aws.amazon.com/certificate-manager/pricing/).
- If the domain has a CAA record, it must list an Amazon certificate authority, or ACM cannot issue the certificate. See [CAA records](https://docs.aws.amazon.com/acm/latest/userguide/setup-caa.html).

The validation records do not change where visitors go, so the Portfolio site stays up while the certificate is issued.

#### Alternate domain names

Add `loganmann.com` and `www.loganmann.com` as [alternate domain names](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/CNAMEs.html) on the distribution, and attach the certificate. The certificate must cover each name. CloudFront serves the domain only after DNS points at the distribution, so this step does not affect the Portfolio site.

#### The apex record

The `www` name can be a CNAME record that points to the distribution's `*.cloudfront.net` name. The apex, `loganmann.com`, cannot. The DNS rules do not allow a CNAME record at the apex.

| Option | How the apex points at CloudFront | Cost |
| --- | --- | --- |
| Move DNS to Route 53 | An [alias record](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/resource-record-sets-choosing-alias-non-alias.html) at the apex | [$0.50 per hosted zone a month](https://aws.amazon.com/route53/pricing/). Alias queries to CloudFront have no charge. |
| Keep DNS at the current provider | An ALIAS or ANAME record, or CNAME flattening, if the provider supports one | No Route 53 charge |

The current DNS provider is not known yet. Open question 9 asks for it.

A Route 53 move also moves every other record for the domain, such as mail records. Copy every existing record into the hosted zone before the name servers change. If the provider cannot point the apex at CloudFront, the site can still use `www.loganmann.com` only, and the bare address would not reach it.

Route 53 adds $0.50 a month. With Route 53, the monthly total is $0.27 + $0.50, or about $0.77, while the pull runs at full speed.

#### Cutover steps

Start only when the new site works on the CloudFront address and the DNS switch is confirmed.

1. Write down every current record for `loganmann.com` and `www.loganmann.com`, with its type, value, and TTL. This list is the rollback.
2. Request the certificate and add the validation records. Wait until ACM shows the certificate as issued.
3. Add the alternate domain names and the certificate to the distribution.
4. If the Portfolio moves to a subdomain, set up that subdomain and check it first.
5. Lower the TTL of the apex and `www` records to 300 seconds. Then wait for the old TTL to pass, so that cached answers expire. A lower TTL shortens how long a resolver keeps the old answer, so a rollback takes effect sooner. Route 53 recommends a TTL between 60 and 900 seconds before a DNS move. See [making Route 53 the DNS service for a domain that's in use](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/migrate-dns-domain-in-use.html).
6. Point `www` at the distribution with a CNAME record. Point the apex with the alias record, or with the provider's ALIAS, ANAME, or flattening record.
7. Open `https://loganmann.com` and `https://www.loganmann.com`. Check that the certificate is valid and that the map loads its data.
8. After a few days with no problem, raise the TTL again.

#### Rollback

Restore the records from step 1. Visitors reach the Portfolio site again after the low TTL passes, within about 5 minutes at a 300-second TTL. Leave the certificate and the alternate domain names in place. They do not change where DNS points.

## Build order

Each step should be its own pull request, except step 2, which is a set of checks.

1. Close the three gaps: the photo tags, the boundary file builder, and the city list. This step is done.
2. Run the remaining Databricks checks: writing to `handoff/`, access from a scheduled job, geometry, and job quota. The checks ran on 2026-12-24. The write to `handoff/`, the scheduled job, and geometry passed. The quota check confirmed at most 5 job tasks at the same time and one `2X-Small` SQL warehouse. The daily quota has no published number, so whether 24 hourly runs fit is still unconfirmed. Sections 1, 2, and 3 record the results. Whether Free Edition can reach the public GitHub repository is also still untested.
3. Add the stop rule and the 50-request budget to `hourly.py` on the PC. This is a separate change. The stop rule is part of the design.
4. Move the validation, spot, and render logic into dbt, and test it on DuckDB.
5. Add the Databricks target and the replay checks.
6. Build the two Lambda functions, the buckets, the roles, and the budget alert.
7. Put the site behind CloudFront with a manual data file.
8. Run the cutover.
9. Point loganmann.com at CloudFront, as the loganmann.com part of section 8 describes.

## 9. Open questions

Some of these questions were resolved on 2026-12-23.

1. **AWS plan.** Decided on 2026-12-23. The project uses the Paid plan on a standalone AWS account with advanced features, not in an organization. The first test account belonged to an AWS Organization, and that organization's AWS-managed policy blocked Databricks from reading S3.
2. **S3 cost.** Is about $0.27 a month acceptable while the pull runs at full speed? It should fall to a few cents when the active cities finish. Route 53 would add $0.50 a month if DNS moves there.
3. **Naha now.** Answered on 2026-12-23. Yes, the 3-page rule goes into the PC version now, as a separate change.
4. **Fewer than 100 photos.** Is it fine for a city like Naha to stay below 100?
5. **Better search words.** May a stalled city get a second search, such as "Naha Okinawa" or "那覇"? Decision 5 says that each city is searched by its own name, so this needs a new decision.
6. **Paused cities.** A separate script starts the paused cities today. In the cloud, should the next city start by itself when the current one finishes, or should each one be started manually?
7. **Add-city command.** A one-line command to add a city is deferred. Should this project include it? See the outline below.
8. **Update speed.** If hourly Databricks runs go over the free quota, is a map update every 3 hours acceptable?
9. **DNS provider.** Which company hosts DNS for loganmann.com, and does it support an ALIAS or ANAME record, or CNAME flattening, at the apex? If it does, DNS can stay there. If it does not, DNS moves to Route 53 for $0.50 a month.
10. **Adobe Portfolio.** Should the Portfolio site move to a subdomain, such as `portfolio.loganmann.com`, before loganmann.com points at the new site?
11. **Root page.** Decided on 2026-12-28. loganmann.com opens the home page, and the map is at `/triplog/`.

### Outline of the add-city command

The command could look like this:

```text
uv run python -m triplog.add_city "Takayama"
```

Adding a city today means a new migration and an entry in `data/cities.json`. The command can do these steps:

1. Look up the city in Nominatim, and show the match and its boundary for a yes or no.
2. Add the city, its names, and its boundary, with the next free `pull_order`.
3. Set its state to `paused`, so that adding a city never spends the request budget.
4. Rebuild the boundary file. The map already picks a color for a new city in `web-shaded/js/colors.js`.

Three choices remain open. Should a new city go to the end of the line or to a specified position? Should it start paused or active? Should the command change the live data directly, or open a pull request for review?
