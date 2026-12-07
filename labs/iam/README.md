# Day 4 IAM and GitHub setup

Use your assigned AWS account, versioned S3 bucket, GitHub repository, and separate Dev and Prod NetBox instances.

## Prepare the GitHub environments first

In your repository, open **Settings → Environments**. Select **day4-plan** or **day4-apply**. Under **Deployment branches and tags**, choose **Selected branches and tags**. Add `refs/pull/*/merge` as the **Branch** rule in `day4-plan` and `main` as the **Branch** rule in `day4-apply`.

In `day4-plan` and `day4-apply`, set `NETBOX_SERVER_URL` to the Prod HTTPS origin without `/api`. Create `day4-dev` with **No restriction** under **Deployment branches and tags** and set `NETBOX_SERVER_URL` to the Dev HTTPS origin. Set `AWS_REGION` to `ap-southeast-2` in all three.

Add `NETBOX_API_TOKEN` under **Environment secrets** in all three environments. Use the Dev write token in `day4-dev`, the read-only Prod token in `day4-plan` and the scoped Prod write token in `day4-apply`. Keep all three values at the environment level. Each workflow requests short-lived AWS credentials with `id-token: write`.

## Fill in the IAM files in AWS

- Replace `<AWS_ACCOUNT_ID>` in the trust files with the 12-digit account ID from `aws sts get-caller-identity`.
- Replace the GitHub owner, repository, and ID placeholders with your repository’s details. Use the OIDC subject format your repository issues for each environment.
- Replace `<BUCKET_NAME>` in the permission files with the exact S3 bucket name you created.

In IAM, add the GitHub OIDC provider if it is missing. Use issuer `https://token.actions.githubusercontent.com` and audience `sts.amazonaws.com`. Leave **Configure trusted identity propagation** unchecked. If **Allow granting permissions to groups** is visible, leave it unchecked as well. Tags are optional.

| Role | Create role → Custom trust policy | Permissions → Add permissions → Create inline policy → JSON |
| --- | --- | --- |
| NetBoxDay4GitHub-plan | [plan-trust.json](plan-trust.json) | [plan-permissions.json](plan-permissions.json) |
| NetBoxDay4GitHub-apply | [apply-trust.json](apply-trust.json) | [apply-permissions.json](apply-permissions.json) |
| NetBoxDay4GitHub-dev | [dev-trust.json](dev-trust.json) | [dev-permissions.json](dev-permissions.json) |

Finish the **Create role** wizard. To add the permissions JSON, go back to **IAM → Roles** and click the role name in the list to open its details. On the **Permissions** tab, choose **Add permissions → Create inline policy**, then select **JSON**. Paste the matching policy, choose **Next**, name it, and choose **Create policy**.

The trust policy controls which GitHub environment can assume each role. The S3 policy allows the Dev role to access `dev/terraform.tfstate` and its lock. The existing Prod roles use `terraform.tfstate` and its lock. ListBucket lets Terraform detect a missing state object before the first apply.

## Add the AWS outputs to GitHub

Add these two values to the environments you already created, before opening a data PR.

| Name | day4-plan value | day4-apply value | day4-dev value |
| --- | --- | --- | --- |
| `TF_STATE_BUCKET` | Verified S3 bucket name | Same S3 bucket name | Same S3 bucket name |
| `AWS_ROLE_ARN` | ARN copied from NetBoxDay4GitHub-plan | ARN copied from NetBoxDay4GitHub-apply | ARN copied from NetBoxDay4GitHub-dev |

In the solo classroom workflow, a successful Terraform change pushed to `main` plans and applies automatically. Review your PR and check the target before merging. Verify the result in your own Actions run, NetBox instance, and S3 bucket. The screenshots in the deck show examples of the evidence to collect.
