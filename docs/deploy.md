# Deploying OfferKavach to AWS

This is the first-deployment guide for the account owner. Everything here is run by you, from your
own machine, with your own AWS credentials. Nothing in the repository or in CI deploys on its own.

- Region: `ap-south-1` (Mumbai).
- Terraform root: `infra/terraform/envs/prod`.
- Local development does not need any of this: run `make up` (see [Local stack](#local-stack)).

## What gets built

```
                      internet
                         |
                 Application Load Balancer (HTTPS, public subnets)
                  |                              |
      /api/v1/webhooks/*                   everything else
                  |                              |
             api service  <--- http://api:8000 --- frontend service
             (FastAPI)       (ECS Service Connect)   (Next.js)
                  |  \
                  |   SQS jobs queue ---> worker service ---> SES (email)
                  |        |  (dead-letter queue + alarm)  \--> model and web-data providers
                  |        |
             RDS PostgreSQL (private subnets)        S3 bucket (uploads, evidence)
```

| Piece | Choice | Why |
| --- | --- | --- |
| Compute | ECS Fargate, three services (`api`, `worker`, `frontend`) on one cluster | No servers to patch. The backend image is shared by the API, the worker and the migration task |
| Public entry | One Application Load Balancer, HTTP redirected to HTTPS | Only `/api/v1/webhooks/*` is routed to the API; every other path goes to the frontend |
| Frontend to API | ECS Service Connect (`http://api:8000`) | See below |
| Database | RDS PostgreSQL 17, `db.t4g.micro`, encrypted, 7 days of backups, deletion protection | The password is created and rotated by RDS in Secrets Manager and never enters Terraform state |
| Queue | SQS with a dead-letter queue | 15 minute visibility timeout, 5 deliveries, alarm when the dead-letter queue is not empty |
| Storage | One private S3 bucket | Versioned, encrypted, public access blocked, TLS only |
| Email | SES domain identity with DKIM and a configuration set | New accounts start in the SES sandbox (step 10) |
| Secrets | Secrets Manager | Terraform creates empty entries; you set the values (steps 4 and 8) |

### Why Service Connect instead of an internal load balancer

The frontend server is the only caller of the API apart from webhooks, so the API needs a private
address inside the VPC. Two options were considered:

- An internal Application Load Balancer: a second load balancer running all month (roughly the same
  fixed charge as the public one) for a single caller.
- **ECS Service Connect (chosen):** ECS adds a small proxy to the `api` and `frontend` tasks. The
  frontend calls `http://api:8000`; the proxy spreads requests over healthy API tasks and retries
  when a task is replaced. It has no fixed charge. The cost is a little CPU and memory inside each
  task, and one thing to remember: the proxy cuts a single request after 60 seconds
  (`api_request_timeout_seconds` in `modules/ecs`; the AWS default would be 15).

The API's security group accepts traffic only from the load balancer and from frontend tasks. The
load balancer forwards to the API only for the webhook path, so the rest of the API cannot be
reached from the internet.

### Two defaults worth knowing

- **`queue_max_receive_count` is 5, not 3.** The worker itself gives up on a job after 4 deliveries
  and marks the alert as failed (`offerkavach.worker.loop.MAX_ATTEMPTS`). If SQS moved the job to the
  dead-letter queue after 3, the worker would never get that fourth delivery and the alert would
  stay "in progress" for ever. Terraform refuses a value below 5.
- **The visibility timeout is set in one place.** `queue_visibility_timeout_seconds` (900) sets the
  queue's timeout and is also passed to the API and the worker as `SQS_VISIBILITY_TIMEOUT_SECONDS`,
  which the worker uses on every receive. Change the variable, not the environment variable:
  Terraform refuses `backend_extra_environment` if it names a setting that Terraform manages.
  The lowest value Terraform accepts is 600. The worker holds an investigation for the timeout
  minus 60 seconds, and a shorter timeout could hand a job to a second worker while the first is
  still working on it.
- **The API may write to S3** (`api_s3_write = true`). Uploaded sheets are stored by the API. It
  cannot delete objects. Set it to `false` only if uploads move elsewhere.

## Before you start

You need:

- An AWS account and credentials with administrator rights for the first apply, and the AWS CLI v2.
- Terraform 1.10 or newer (1.17 was used to write this), Docker, and `git`.
- A domain you control, and access to its DNS. Two names are used below as examples:
  `app.example.com` for the dashboard and `example.com` for email.
- An **issued** ACM certificate for the dashboard host name, **in ap-south-1**. Request it in the
  ACM console with DNS validation and wait until its status is "Issued".
- The web-data provider API key (Context.dev) and the model API key (Anthropic), unless the model
  will run on Amazon Bedrock (see [Running the model on Bedrock](#running-the-model-on-bedrock)).

Set these once in your shell. All later commands use them.

```sh
export AWS_REGION=ap-south-1
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
cd infra/terraform/envs/prod
```

## 1. Create the Terraform state bucket

Terraform keeps its record of what it created in an S3 bucket. Create it once, by hand. Bucket
names are global, so include your account id.

```sh
STATE_BUCKET=offerkavach-tfstate-$AWS_ACCOUNT_ID

aws s3api create-bucket --bucket $STATE_BUCKET --region $AWS_REGION \
  --create-bucket-configuration LocationConstraint=$AWS_REGION
aws s3api put-bucket-versioning --bucket $STATE_BUCKET \
  --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket $STATE_BUCKET \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

cp backend.hcl.example backend.hcl      # then put $STATE_BUCKET in it
terraform init -backend-config=backend.hcl
```

`backend.hcl` holds no secret, but it names your account's bucket. Commit it or not, as you prefer.

## 2. Fill in the variables

```sh
cp terraform.tfvars.example terraform.tfvars    # ignored by git
```

Required values:

| Variable | Meaning |
| --- | --- |
| `app_domain_name` | Host name of the dashboard, for example `app.example.com` |
| `certificate_arn` | The ACM certificate for that host name |
| `ses_domain` | Domain that email is sent from |
| `email_from` | From address on that domain, address only (`alerts@example.com`, no display name) |
| `backend_image_tag`, `frontend_image_tag` | Image tags you will push in step 5. Use the git commit: `git rev-parse --short HEAD` |

Optional values are listed, with their defaults, in `terraform.tfvars.example`. The ones worth a
decision now are `nat_mode` (cost, see below), `alarm_email` (who hears about failed jobs) and
`cpu_architecture`.

`cpu_architecture` defaults to `ARM64` because Graviton tasks are cheaper and an Apple Silicon Mac
builds ARM images natively. The images must be built for the same architecture: step 5 builds
`linux/arm64` for `ARM64` and `linux/amd64` for `X86_64`. A mismatch shows up as
`exec format error` in the task logs.

`email_from` must be an address on `ses_domain` (or one of its subdomains). Terraform rejects
anything else, because SES would refuse every message.

## 3. Create the image repositories and the empty secrets

The services cannot start until their images and secrets exist, so create those two pieces first.

```sh
terraform apply -target=module.ecr -target=module.secrets
```

Terraform warns that `-target` is for exceptional use. This first-deployment ordering is that case.

## 4. Set the secret values

Terraform created four empty entries. Three are set now; the fourth, `seed-password`, is used only
in step 8. Put the values in with the CLI so they never touch the repository or Terraform state.

`read -rs` waits for you to type a value and shows nothing, so it stays out of your shell history.
The `-r` keeps a backslash as you typed it. The value then reaches the AWS CLI through a pipe:
`file:///dev/stdin` tells the CLI to read the value from its input. This way the value is never
part of a command line, which other users of the same machine could list. (`printf` is part of
the shell and starts no program of its own.)

```sh
# 1. Login token signing key: generate one
openssl rand -base64 48 | tr -d '\n' | aws secretsmanager put-secret-value \
  --secret-id offerkavach-prod/jwt-secret --secret-string file:///dev/stdin

# 2. Web-data provider key
IFS= read -rs CONTEXTDEV_KEY
printf '%s' "$CONTEXTDEV_KEY" | aws secretsmanager put-secret-value \
  --secret-id offerkavach-prod/contextdev-api-key --secret-string file:///dev/stdin
unset CONTEXTDEV_KEY

# 3. Model provider key
IFS= read -rs MODEL_KEY
printf '%s' "$MODEL_KEY" | aws secretsmanager put-secret-value \
  --secret-id offerkavach-prod/model-api-key --secret-string file:///dev/stdin
unset MODEL_KEY
```

Every secret that a task receives must have a value, or the task fails to start. If the model runs on Bedrock only, set `inject_model_api_key = false`
and skip the third secret. `seed-password` is given only to the run-once seed task, so the services
and the migration start without it.

A task reads its secrets when it starts. After changing a value, restart the services:
`aws ecs update-service --cluster offerkavach-prod --service worker --force-new-deployment`
(and the same for `api`).

The database password is not in this list. RDS creates it and Terraform only passes its location
to the tasks.

## 5. Build and push the images

Run from the repository root. Repository tags are immutable, so every build needs a new tag.

```sh
cd "$(git rev-parse --show-toplevel)"
TAG=$(git rev-parse --short HEAD)
REGISTRY=$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com
# Must match cpu_architecture in terraform.tfvars:
#   ARM64 (the default) -> linux/arm64        X86_64 -> linux/amd64
PLATFORM=linux/arm64

aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $REGISTRY

docker build --platform $PLATFORM -t $REGISTRY/offerkavach/backend:$TAG backend
docker build --platform $PLATFORM -t $REGISTRY/offerkavach/frontend:$TAG frontend
docker push $REGISTRY/offerkavach/backend:$TAG
docker push $REGISTRY/offerkavach/frontend:$TAG
```

Put the same `$TAG` in `backend_image_tag` and `frontend_image_tag` in `terraform.tfvars`. If you
set `cpu_architecture = "X86_64"`, use `PLATFORM=linux/amd64` above. Building for the other
architecture than your machine's works through emulation, only slower.

## 6. Apply everything

```sh
cd infra/terraform/envs/prod
terraform plan -out=tfplan      # read it
terraform apply tfplan
```

The first apply takes about 15 minutes; most of that is the database. Keep the outputs at hand:

```sh
terraform output
```

The services start straight away. The API answers its health check, but the database is still
empty until the next step.

## 7. Run the database migration

Migrations run as a one-off task that uses the same image with the command `alembic upgrade head`.

```sh
CLUSTER=$(terraform output -raw ecs_cluster_name)
NETWORK=$(terraform output -raw run_task_network_configuration)

TASK=$(aws ecs run-task --cluster $CLUSTER --launch-type FARGATE \
  --task-definition $(terraform output -raw migrate_task_definition) \
  --network-configuration "$NETWORK" \
  --query 'tasks[0].taskArn' --output text)

aws ecs wait tasks-stopped --cluster $CLUSTER --tasks $TASK
aws ecs describe-tasks --cluster $CLUSTER --tasks $TASK \
  --query 'tasks[0].containers[0].exitCode'          # must print 0
aws logs tail /ecs/offerkavach-prod/migrate --since 15m
```

## 8. Create the first officer

A separate run-once task, `seed`, creates the college and its first officer. The officer's details
go in a command override. The password does not: the task reads it from the `seed-password` secret
as `SEED_PASSWORD`, so it never appears in a command or in the `RunTask` call that CloudTrail
records. The task gets the database login and this password and no other secret. Its task role,
which is what the code inside the container runs as, has no AWS permissions. Its separate
execution role, which ECS itself uses to start the task, can pull the image, read those two
secrets and write the logs, and nothing else.

First store the password (at least 10 characters), in the same way as the secrets in step 4:

```sh
IFS= read -rs SEED_PASSWORD
printf '%s' "$SEED_PASSWORD" | aws secretsmanager put-secret-value \
  --secret-id offerkavach-prod/seed-password --secret-string file:///dev/stdin
unset SEED_PASSWORD
```

Then run the task. The container is named `seed`.

```sh
cat > /tmp/seed.json <<'EOF'
{
  "containerOverrides": [
    {
      "name": "seed",
      "command": [
        "python", "-m", "offerkavach.seed",
        "--college", "Your College Name",
        "--email", "officer@yourcollege.edu",
        "--name", "Officer Name"
      ]
    }
  ]
}
EOF

TASK=$(aws ecs run-task --cluster $CLUSTER --launch-type FARGATE \
  --task-definition $(terraform output -raw seed_task_definition) \
  --network-configuration "$NETWORK" --overrides file:///tmp/seed.json \
  --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster $CLUSTER --tasks $TASK
aws ecs describe-tasks --cluster $CLUSTER --tasks $TASK \
  --query 'tasks[0].containers[0].exitCode'          # must print 0
aws logs tail /ecs/offerkavach-prod/seed --since 15m       # "Created officer ..."
rm /tmp/seed.json
```

Do not add `--password` to the command: that would put it back into CloudTrail. Running the task
again for an email that already exists changes nothing, including the password.

If the task does not start, ask ECS for the reason:

```sh
aws ecs describe-tasks --cluster $CLUSTER --tasks $TASK \
  --query 'tasks[0].stoppedReason' --output text
```

A reason that begins with `ResourceInitializationError` means ECS could not prepare the task. Read
the rest of the message: it names what failed. Possible causes:

- the `seed-password` secret has no value yet;
- the task cannot reach Secrets Manager or the image registry (check `$NETWORK`);
- the task is not allowed to read one of its secrets.

**After the first sign-in (step 9)** the officer should change the password on the Account page of
the dashboard. Then overwrite the secret with a random value. Run this twice:

```sh
openssl rand -base64 48 | tr -d '\n' | aws secretsmanager put-secret-value \
  --secret-id offerkavach-prod/seed-password --secret-string file:///dev/stdin
```

Why twice: Secrets Manager labels the newest value `AWSCURRENT` and the one before it
`AWSPREVIOUS`. After two runs the first password has neither label, so nothing that reads the
secret in the normal way can get it.

That does not erase it. Secrets Manager has no command that deletes one version. It removes
versions without a label by itself, but only once a secret has more than 100 versions. Until
then, someone who is allowed to read this secret can still fetch the old value by its version
ID. This is why the order matters: the officer changes the password first. From then on the old
value opens nothing, wherever a copy of it remains.

Keep the secret itself: Terraform owns it, and the seed task does not start without it.

### Creating another officer later

The seed task can create the first officer of another college in the same way. By then the secret
holds a random value that nobody knows, so do these steps in order each time:

1. Store a password you know in `seed-password`, as at the start of this step.
2. Run the seed task with the new college, email and name.
3. Let the new officer sign in and change the password.
4. Overwrite the secret twice with a random value, as above.

Do not skip the first step. The new officer would get the random value as the password and could
not sign in, and the seed task cannot repair that: it never changes an officer who already exists.

## 9. Point the domain at the load balancer

Add one DNS record for `app_domain_name`:

- Route 53: an alias A record to `terraform output -raw alb_dns_name` (zone id in `alb_zone_id`).
- Any other DNS host: a CNAME to `terraform output -raw alb_dns_name`.

Then check:

```sh
curl -I https://app.example.com/login                              # 200 from the dashboard
curl -i -X POST https://app.example.com/api/v1/webhooks/contextdev # an answer from the API (not the login page)
curl -i https://app.example.com/healthz                            # NOT the API: only the webhook path is public
```

Sign in with the officer from step 8, change the password on the Account page, and then overwrite
the `seed-password` secret as described at the end of step 8.

## 10. Email: verify the domain and leave the SES sandbox

1. Print the DNS records and add them to the DNS zone of `ses_domain`:

   ```sh
   terraform output ses_dns_records
   ```

   The three `dkim` CNAME records are required. The `dmarc` TXT record is a suggestion; add it
   unless the domain already has a DMARC record. `mail_from` is empty unless you set
   `ses_mail_from_subdomain`.

2. Wait for verification (usually minutes, sometimes longer):

   ```sh
   aws sesv2 get-email-identity --email-identity example.com \
     --query '[VerifiedForSendingStatus, DkimAttributes.Status]'     # [true, "SUCCESS"]
   ```

3. **A new SES account is in the sandbox.** Until AWS approves production access it can only send
   to addresses or domains you have verified, and only about 200 messages a day. Emails to HR
   contacts will be rejected until then. Request production access in the SES console
   ("Account dashboard", "Request production access") and describe the use: transactional email
   to company HR contacts, each one approved by a placement officer before sending, with bounce and
   complaint handling through the account-level suppression list. Approval usually takes about a
   day and is AWS's decision.

   While waiting, test with a recipient on your own verified domain. The worker is allowed to send
   only as `email_from` through this one identity, and in the sandbox SES also checks the
   recipient's identity, so a separately verified outside address may still be refused.

## 11. Webhooks

Terraform sets `PUBLIC_API_BASE_URL` to `https://<app_domain_name>`. When the app creates monitors
at the web-data provider it registers `https://<app_domain_name>/api/v1/webhooks/contextdev` as the
callback, so there is nothing to type into the provider's dashboard. The value is printed as
`terraform output webhook_base_url`.

Two consequences:

- Do step 9 before uploading the first sheet, or the provider will be given a URL that does not
  resolve yet.
- If the domain ever changes, existing monitors still point at the old one. Re-sync them after
  changing `app_domain_name`.

## Later deployments

```sh
# 1. Build and push with a new tag (step 5), then set both *_image_tag variables.

# 2. Register the new migration task definition only, and run it (step 7).
terraform apply -target=module.ecs.aws_ecs_task_definition.migrate
#    ... run-task as in step 7 ...

# 3. Roll the services.
terraform apply
```

The migration runs while the old version is still serving, so migrations must work with the
previous release's code (add columns first, remove them in a later release).

ECS starts new tasks, waits for them to be healthy, then stops the old ones. If the new tasks keep
failing, the deployment circuit breaker rolls the service back to the previous task definition.
To go back by hand, set the image tags to the previous value and apply.

A worker that is told to stop finishes the job in hand and has 120 seconds to do so (the Fargate
maximum). If an investigation needs longer, the job returns to the queue after the visibility
timeout and runs again; handlers are written to be safe to run twice.

### Upgrading PostgreSQL to a new major version

Minor versions are applied by RDS in the maintenance window. A major version is a deliberate
change: take a snapshot, then set `db_engine_major_version` to the new version together with
`db_allow_major_version_upgrade = true` and apply. RDS rejects the version change without that
flag. The upgrade happens in the next maintenance window and includes downtime. Set the flag back
to `false` afterwards.

## Day to day

| Task | Command |
| --- | --- |
| Follow logs | `aws logs tail /ecs/offerkavach-prod/worker --follow` (also `api`, `frontend`, `migrate`) |
| See failed jobs | `aws sqs receive-message --queue-url $(terraform output -raw dead_letter_queue_url) --max-number-of-messages 10 --visibility-timeout 0` |
| Retry failed jobs | SQS console, open the dead-letter queue, "Start DLQ redrive" |
| Restart a service | `aws ecs update-service --cluster offerkavach-prod --service worker --force-new-deployment` |
| Read the database password | `aws secretsmanager get-secret-value --secret-id $(terraform output -raw database_secret_arn)` |

Alarms go to the SNS topic `offerkavach-prod-alarms`. With `alarm_email` set, AWS sends a
confirmation email that must be clicked once. There are two alarms: the dead-letter queue is not
empty, and the oldest waiting job is more than an hour old.

Scaling:

- `api` and `frontend` add tasks when average CPU stays above 60% (1 to 3 tasks by default).
- `worker` adds a task when jobs have been waiting for two minutes, and returns to the minimum
  only after the queue has had nothing waiting and nothing in progress for 10 minutes, so scale-in
  does not stop a worker in the middle of an investigation.

## Running the model on Bedrock

1. Make sure the account has access to the Anthropic model you want in Bedrock.
2. In `terraform.tfvars`: `enable_bedrock = true`, `inject_model_api_key = false`, and set
   `agent_model` to the `provider:model` string the backend understands for Bedrock (the backend
   passes it to LangChain's `init_chat_model`, so the provider prefix is `bedrock_converse:`
   followed by the model or inference profile id).
3. `terraform apply`.

With `enable_bedrock = true` the worker role may call `bedrock:InvokeModel` and
`bedrock:InvokeModelWithResponseStream` on Anthropic models and inference profiles only. Narrow it
further with `bedrock_resource_arns`.

## Monthly cost

**These are estimates, not quotes.** They were worked out from approximate ap-south-1 on-demand
prices as remembered when this was written, for the default configuration running all month
(730 hours), with light traffic. Check the [AWS Pricing Calculator](https://calculator.aws/) before
relying on any figure. Taxes, data transfer beyond a few GB, and support plans are not included.

| Item | Assumption | Estimate (USD / month) |
| --- | --- | --- |
| Fargate `api` | 1 task, 0.5 vCPU, 1 GB, ARM | 15 |
| Fargate `worker` | 1 task, 1 vCPU, 2 GB, ARM | 30 |
| Fargate `frontend` | 1 task, 0.25 vCPU, 0.5 GB, ARM | 8 |
| Application Load Balancer | 1 load balancer, low traffic | 20 |
| NAT gateway | `nat_mode = "single"`: about 0.056 per hour plus about 0.056 per GB processed | 43 |
| Public IPv4 addresses | 2 for the load balancer, 1 for the NAT gateway, 0.005 per hour each | 11 |
| RDS PostgreSQL | `db.t4g.micro`, single AZ, 20 GB gp3, 7 days of backups | 16 |
| Secrets Manager | 5 secrets (3 app secrets, the seed password and the database password) | 2 |
| CloudWatch | a few GB of logs kept 30 days, 4 alarms | 3 |
| S3, SQS, SES, ECR | small volumes; SES is about 0.10 per 1,000 emails | 2 |
| **Total** | | **about 150** |

Not in the table, and likely larger than any single line once the product is in use: the model
provider's charges for each investigation and the web-data provider's subscription. Those are
billed by the providers, not by AWS (unless the model runs on Bedrock).

### What NAT costs, and the alternative

Tasks in private subnets need a NAT gateway to reach the model provider, the web-data provider and
AWS APIs.

| `nat_mode` | What you get | Estimate (USD / month) |
| --- | --- | --- |
| `single` (default) | One gateway. If its availability zone fails, outbound calls stop until it recovers | about 45 including its public IP |
| `per_az` | One gateway per zone | about 90 |
| `none` | No gateway. Tasks run in the public subnets with their own public IPs; their security groups still refuse all inbound traffic except from the load balancer. The database stays in private subnets | about 11 for three task IPs |

`none` is a reasonable choice for an early-stage product. The trade-offs: outbound traffic no
longer comes from one fixed IP address (which matters only if a provider wants an allow-list), and
protection rests on security groups alone rather than on security groups plus private subnets.
Switching modes later replaces the tasks but not the database.

### Ways to run cheaper

Roughly in order of saving per unit of risk:

1. **`nat_mode = "none"`**: saves about 35 a month net (see above).
2. **Scale the worker to zero when idle**: `task_counts.worker = { min = 0, max = 3 }` saves up to
   about 30 a month. The first job after an idle period waits about 3 to 5 minutes for a worker to
   start, because SQS metrics reach CloudWatch with a delay. Acceptable when alerts are not
   time-critical to the minute.
3. **Smaller tasks**: `task_sizes.api = { cpu = 256, memory = 512 }` and
   `task_sizes.worker = { cpu = 512, memory = 1024 }` save about 20 a month. Watch memory in the
   ECS console for a week before and after.
4. **Run the API and the worker in one task**: saves one task (about 15 to 30 a month). This is not
   a switch; it needs three edits in `infra/terraform`:
   - in `modules/ecs/main.tf`, add the `worker` container definition to the `api` task definition's
     container list (same image, command `python -m offerkavach.worker`, `essential = true`);
   - in `modules/iam/main.tf`, attach the worker policy to the API task role as well, and give the
     API execution role the worker's secrets;
   - set `task_counts.worker = { min = 0, max = 0 }`.

   The price is coupling: every API deployment or restart interrupts a running investigation, the
   API and the worker can no longer scale separately, and the API's permissions grow to include
   sending email. Worth it only while traffic is tiny.
5. **Fargate Spot for the worker**: the cluster already has the `FARGATE_SPOT` capacity provider
   enabled. Changing the worker service to use it cuts its compute price by more than half, at the
   cost of occasional two-minute-notice interruptions, which the queue retries. This needs a small
   edit to the worker service in `modules/ecs/main.tf` (replace `launch_type` with a
   `capacity_provider_strategy` block).
6. **Shorter log retention**: `log_retention_days = 7`.

Things not worth cutting: database backups, deletion protection, bucket versioning, the
dead-letter queue.

### Not included yet

These were left out to keep the first version small. Add them when the need is real:

- AWS WAF on the load balancer (rate limiting for the login and webhook paths).
- Load balancer access logs.
- A second database instance (`db_multi_az = true`, roughly doubles the database line).
- A deploy pipeline. CI only checks the code; it holds no AWS credentials.

## Removing everything

`terraform destroy` will stop at the database, the load balancer and the bucket, on purpose. To
really remove the stack: set `db_deletion_protection = false` and `alb_deletion_protection = false`,
apply, empty the S3 bucket (including old versions), then destroy. The database writes a final
snapshot named `offerkavach-prod-final`; delete it by hand if it is not wanted. Secrets stay
recoverable for 7 days after deletion, which blocks re-creating them under the same name during
that time.

## Local stack

```sh
make up        # Postgres, ElasticMQ, migrations, API, worker, dashboard
SEED_PASSWORD='a-long-password' make seed args='--college "Test College" --email me@example.edu --name "Me"'
open http://localhost:3000
make logs s=worker
make down      # make clean also deletes the database volume
```

The local stack runs offline: fake web provider, console email, files on a Docker volume. The API
and the worker are separate containers, so they share a real queue: ElasticMQ, a small
SQS-compatible server that needs no account. Both containers reach it through the standard
`AWS_ENDPOINT_URL_SQS` variable, so the app uses the same SQS code as in AWS. LocalStack was not
used because its recent releases ask for an account token, and the local stack should need no
account at all.

Running a real investigation locally needs `ANTHROPIC_API_KEY` in your shell (or in a root `.env`
file, which git ignores); `WEB_PROVIDER=contextdev` and `CONTEXTDEV_API_KEY` switch on live web
data. Host ports can be moved with `POSTGRES_PORT`, `API_PORT`, `FRONTEND_PORT` and `SQS_PORT`.

The API and the worker start only after ElasticMQ reports healthy (its jobs queue exists).
`SQS_VISIBILITY_TIMEOUT_SECONDS` in `docker-compose.yml` is 900, the same as
`defaultVisibilityTimeout` in `infra/local/elasticmq.conf`; change the two together. On
`make down` a worker gets 120 seconds to finish the investigation in hand, the same as in ECS.
