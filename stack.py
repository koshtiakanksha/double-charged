from aws_cdk import (
    CfnOutput, Duration, RemovalPolicy, Stack,
    aws_apigatewayv2 as apigw,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_dynamodb as ddb,
    aws_lambda as lambda_,
    aws_lambda_event_sources as sources,
    aws_logs as logs,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
    aws_sqs as sqs,
)
from aws_cdk.aws_apigatewayv2_authorizers import HttpJwtAuthorizer
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration

import robot


class DoubleChargedStack(Stack):
    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        table = ddb.Table(
            self, "Runs",
            partition_key=ddb.Attribute(name="pk", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="sk", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            removal_policy=RemovalPolicy.DESTROY,
        )

        def function(name, handler, env):
            return lambda_.Function(
                self, name,
                runtime=lambda_.Runtime.PYTHON_3_13,
                code=lambda_.Code.from_asset("lambda"),
                handler=handler,
                timeout=Duration.seconds(10),
                environment={"TABLE": table.table_name, **env},
                log_group=logs.LogGroup(
                    self, f"{name}Logs",
                    retention=logs.RetentionDays.ONE_WEEK,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
            )

        queues = {}
        for lane in ("naive", "safe"):
            dlq = sqs.Queue(self, f"{lane}-dlq", retention_period=Duration.days(4))
            queues[lane] = sqs.Queue(
                self, f"{lane}-orders",
                visibility_timeout=Duration.seconds(60),
                dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=3, queue=dlq),
            )
            # Each worker also runs its cafe's order flow, so it sends the next step.
            env = {f"{lane.upper()}_QUEUE": queues[lane].queue_url}
            worker = function(f"{lane}-worker", f"worker.{lane}", env)
            worker.add_event_source(
                sources.SqsEventSource(queues[lane], batch_size=1, max_concurrency=2)
            )
            table.grant(worker, "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem")
            if lane == "safe":  # reads a whole visit, to count the score
                table.grant(worker, "dynamodb:Query")
            queues[lane].grant_send_messages(worker)

        api_fn = function("api", "api.handler", {
            "NAIVE_QUEUE": queues["naive"].queue_url,
            "SAFE_QUEUE": queues["safe"].queue_url,
            "DAILY_LIMIT": "500",
        })
        table.grant(api_fn, "dynamodb:Query", "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem")
        for queue in queues.values():
            queue.grant_send_messages(api_fn)

        # The web page: stored in a private bucket, delivered by CloudFront.
        bucket = s3.Bucket(
            self, "WebBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )
        site = cloudfront.Distribution(
            self, "Site",
            default_root_object="index.html",
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            ),
        )
        s3deploy.BucketDeployment(
            self, "UploadSite",
            sources=[s3deploy.Source.asset("web")],
            destination_bucket=bucket,
            distribution=site,  # clears CloudFront's saved copy after each upload
        )
        site_url = f"https://{site.distribution_domain_name}"

        api = apigw.HttpApi(
            self, "Api",
            create_default_stage=False,
            cors_preflight=apigw.CorsPreflightOptions(
                allow_origins=[site_url],
                allow_methods=[apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST],
                allow_headers=["content-type"],  # lets the page send JSON
            ),
        )
        stage = api.add_stage(
            "live", stage_name="$default", auto_deploy=True,
            throttle=apigw.ThrottleSettings(rate_limit=10, burst_limit=20),
        )
        integration = HttpLambdaIntegration("ApiIntegration", api_fn)
        api.add_routes(path="/runs", methods=[apigw.HttpMethod.POST], integration=integration)
        api.add_routes(path="/runs/{id}", methods=[apigw.HttpMethod.GET], integration=integration)
        api.add_routes(path="/menu", methods=[apigw.HttpMethod.GET], integration=integration)
        api.add_routes(path="/score", methods=[apigw.HttpMethod.GET], integration=integration)
        api.add_routes(path="/visits", methods=[apigw.HttpMethod.POST], integration=integration)
        api.add_routes(path="/visits/{id}", methods=[apigw.HttpMethod.GET], integration=integration)
        api.add_routes(path="/visits/{id}/table", methods=[apigw.HttpMethod.POST], integration=integration)
        api.add_routes(path="/visits/{id}/orders", methods=[apigw.HttpMethod.POST], integration=integration)
        api.add_routes(
            path="/visits/{id}/orders/{order_id}/pickup",
            methods=[apigw.HttpMethod.POST], integration=integration,
        )
        # Only for my test robot. API Gateway checks that GitHub signed its pass, and
        # lambda/robot_rules.py checks that the pass is from my repository.
        github_pass = HttpJwtAuthorizer(
            "GitHubPass", "https://token.actions.githubusercontent.com",
            jwt_audience=[robot.AUDIENCE],
        )
        for path in ("/robot/visits", "/robot/visits/{id}/result"):
            api.add_routes(
                path=path, methods=[apigw.HttpMethod.POST],
                integration=integration, authorizer=github_pass,
            )
        CfnOutput(self, "ApiUrl", value=stage.url)
        CfnOutput(self, "SiteUrl", value=site_url)
