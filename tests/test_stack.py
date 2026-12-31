import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from stack import DoubleChargedStack


@pytest.fixture(scope="module")
def template():
    return Template.from_stack(DoubleChargedStack(cdk.App(), "Test"))


def test_bucket_is_private(template):
    template.resource_count_is("AWS::S3::Bucket", 1)
    template.has_resource_properties("AWS::S3::Bucket", {
        "PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True,
            "BlockPublicPolicy": True,
            "IgnorePublicAcls": True,
            "RestrictPublicBuckets": True,
        },
    })


def test_cloudfront_uses_https_and_reads_the_private_bucket(template):
    template.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)
    template.has_resource_properties("AWS::CloudFront::Distribution", {
        "DistributionConfig": Match.object_like({
            "DefaultRootObject": "index.html",
            "DefaultCacheBehavior": Match.object_like({
                "ViewerProtocolPolicy": "redirect-to-https",
            }),
        }),
    })


def test_only_the_site_can_call_the_api_from_a_browser(template):
    (site_id,) = template.find_resources("AWS::CloudFront::Distribution")
    template.has_resource_properties("AWS::ApiGatewayV2::Api", {
        "CorsConfiguration": Match.object_like({
            "AllowOrigins": [
                {"Fn::Join": ["", ["https://", {"Fn::GetAtt": [site_id, "DomainName"]}]]},
            ],
        }),
    })


def test_no_web_firewall(template):
    template.resource_count_is("AWS::WAFv2::WebACL", 0)


def test_api_routes(template):
    routes = template.find_resources("AWS::ApiGatewayV2::Route").values()
    assert {route["Properties"]["RouteKey"] for route in routes} == {
        "POST /runs", "GET /runs/{id}", "GET /menu", "GET /score",
        "POST /visits", "GET /visits/{id}", "POST /visits/{id}/table",
        "POST /visits/{id}/orders", "POST /visits/{id}/orders/{order_id}/pickup",
        "POST /robot/visits", "POST /robot/visits/{id}/result",
    }


def test_only_the_robot_addresses_need_a_pass_from_github(template):
    routes = template.find_resources("AWS::ApiGatewayV2::Route").values()
    assert {route["Properties"]["RouteKey"] for route in routes
            if route["Properties"].get("AuthorizationType") == "JWT"} == {
        "POST /robot/visits", "POST /robot/visits/{id}/result",
    }
    template.has_resource_properties("AWS::ApiGatewayV2::Authorizer", {
        "AuthorizerType": "JWT",
        "JwtConfiguration": {
            "Issuer": "https://token.actions.githubusercontent.com",
            "Audience": ["try-to-break-my-cafe-robot"],
        },
    })
