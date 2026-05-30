from aws_cdk import (
    Stack,
    Duration,
    RemovalPolicy,
    CfnOutput,
    aws_s3 as s3,
    aws_s3_deployment as s3_deployment,
    aws_dynamodb as dynamodb,
    aws_lambda as lambda_,
    aws_apigatewayv2 as apigwv2,
    aws_iam as iam,
)
from constructs import Construct
from pathlib import Path


class LambdaCompareStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        data_bucket = s3.Bucket(
            self, "DataBucket",
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        s3_deployment.BucketDeployment(
            self, "DeployData",
            sources=[s3_deployment.Source.asset(str(Path(__file__).parent.parent.parent / "data"))],
            destination_bucket=data_bucket,
            exclude=["generate_data.py", "*.pyc", "__pycache__"],
        )

        python_table = dynamodb.Table(
            self, "PythonRegistrations",
            table_name="PythonRegistrations",
            partition_key=dynamodb.Attribute(
                name="registration_id",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        rust_table = dynamodb.Table(
            self, "RustRegistrations",
            table_name="RustRegistrations",
            partition_key=dynamodb.Attribute(
                name="registration_id",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        # WebSocket API
        ws_api = apigwv2.CfnApi(
            self, "WebSocketApi",
            name="lambda-compare-ws",
            protocol_type="WEBSOCKET",
            route_selection_expression="$request.body.action",
        )

        # Python Lambda
        python_lambda = lambda_.Function(
            self, "PythonProcessor",
            function_name="lambda-compare-python",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=lambda_.Code.from_asset(
                str(Path(__file__).parent.parent.parent / "lambdas" / "python_processor")
            ),
            memory_size=1024,
            timeout=Duration.minutes(15),
            architecture=lambda_.Architecture.ARM_64,
            environment={
                "BUCKET_NAME": data_bucket.bucket_name,
                "TABLE_NAME": python_table.table_name,
            },
        )

        # Rust Lambda
        rust_asset_path = str(
            Path(__file__).parent.parent.parent
            / "lambdas" / "rust_processor" / "target" / "lambda" / "rust_processor"
        )

        rust_lambda = lambda_.Function(
            self, "RustProcessor",
            function_name="lambda-compare-rust",
            runtime=lambda_.Runtime.PROVIDED_AL2023,
            handler="bootstrap",
            code=lambda_.Code.from_asset(rust_asset_path),
            memory_size=1024,
            timeout=Duration.minutes(15),
            architecture=lambda_.Architecture.ARM_64,
            environment={
                "BUCKET_NAME": data_bucket.bucket_name,
                "TABLE_NAME": rust_table.table_name,
            },
        )

        # Grant S3 and DynamoDB access
        data_bucket.grant_read(python_lambda)
        data_bucket.grant_read(rust_lambda)
        python_table.grant_write_data(python_lambda)
        rust_table.grant_write_data(rust_lambda)

        # Verify Lambda (compares both DynamoDB tables)
        verify_lambda = lambda_.Function(
            self, "VerifyHandler",
            function_name="lambda-compare-verify",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=lambda_.Code.from_asset(
                str(Path(__file__).parent.parent.parent / "lambdas" / "verify")
            ),
            memory_size=256,
            timeout=Duration.minutes(2),
            architecture=lambda_.Architecture.ARM_64,
            environment={
                "RUST_TABLE": rust_table.table_name,
                "PYTHON_TABLE": python_table.table_name,
            },
        )
        python_table.grant_read_data(verify_lambda)
        rust_table.grant_read_data(verify_lambda)

        # Configure Lambda (updates memory/vCPU on processor Lambdas)
        configure_lambda = lambda_.Function(
            self, "ConfigureHandler",
            function_name="lambda-compare-configure",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=lambda_.Code.from_asset(
                str(Path(__file__).parent.parent.parent / "lambdas" / "configure")
            ),
            memory_size=256,
            timeout=Duration.minutes(2),
            architecture=lambda_.Architecture.ARM_64,
        )
        configure_lambda.add_to_role_policy(iam.PolicyStatement(
            actions=[
                "lambda:UpdateFunctionConfiguration",
                "lambda:GetFunctionConfiguration",
            ],
            resources=[
                python_lambda.function_arn,
                rust_lambda.function_arn,
            ],
        ))

        # Connection handler (simple connect/disconnect)
        connect_handler = lambda_.Function(
            self, "ConnectHandler",
            function_name="lambda-compare-connect",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline(
                'def handler(event, context):\n    return {"statusCode": 200}'
            ),
            timeout=Duration.seconds(10),
            architecture=lambda_.Architecture.ARM_64,
        )

        # WebSocket integrations
        connect_integration = apigwv2.CfnIntegration(
            self, "ConnectIntegration",
            api_id=ws_api.ref,
            integration_type="AWS_PROXY",
            integration_uri=f"arn:aws:apigateway:{self.region}:lambda:path/2015-03-31/functions/{connect_handler.function_arn}/invocations",
        )

        python_integration = apigwv2.CfnIntegration(
            self, "PythonIntegration",
            api_id=ws_api.ref,
            integration_type="AWS_PROXY",
            integration_uri=f"arn:aws:apigateway:{self.region}:lambda:path/2015-03-31/functions/{python_lambda.function_arn}/invocations",
        )

        rust_integration = apigwv2.CfnIntegration(
            self, "RustIntegration",
            api_id=ws_api.ref,
            integration_type="AWS_PROXY",
            integration_uri=f"arn:aws:apigateway:{self.region}:lambda:path/2015-03-31/functions/{rust_lambda.function_arn}/invocations",
        )

        verify_integration = apigwv2.CfnIntegration(
            self, "VerifyIntegration",
            api_id=ws_api.ref,
            integration_type="AWS_PROXY",
            integration_uri=f"arn:aws:apigateway:{self.region}:lambda:path/2015-03-31/functions/{verify_lambda.function_arn}/invocations",
        )

        configure_integration = apigwv2.CfnIntegration(
            self, "ConfigureIntegration",
            api_id=ws_api.ref,
            integration_type="AWS_PROXY",
            integration_uri=f"arn:aws:apigateway:{self.region}:lambda:path/2015-03-31/functions/{configure_lambda.function_arn}/invocations",
        )

        # Routes
        connect_route = apigwv2.CfnRoute(
            self, "ConnectRoute",
            api_id=ws_api.ref,
            route_key="$connect",
            target=f"integrations/{connect_integration.ref}",
        )

        disconnect_route = apigwv2.CfnRoute(
            self, "DisconnectRoute",
            api_id=ws_api.ref,
            route_key="$disconnect",
            target=f"integrations/{connect_integration.ref}",
        )

        python_route = apigwv2.CfnRoute(
            self, "PythonRoute",
            api_id=ws_api.ref,
            route_key="run_python",
            target=f"integrations/{python_integration.ref}",
        )

        rust_route = apigwv2.CfnRoute(
            self, "RustRoute",
            api_id=ws_api.ref,
            route_key="run_rust",
            target=f"integrations/{rust_integration.ref}",
        )

        verify_route = apigwv2.CfnRoute(
            self, "VerifyRoute",
            api_id=ws_api.ref,
            route_key="verify",
            target=f"integrations/{verify_integration.ref}",
        )

        configure_route = apigwv2.CfnRoute(
            self, "ConfigureRoute",
            api_id=ws_api.ref,
            route_key="configure",
            target=f"integrations/{configure_integration.ref}",
        )

        # Deploy the WebSocket API (new logical ID forces redeployment)
        deployment = apigwv2.CfnDeployment(
            self, "WebSocketDeploymentV3",
            api_id=ws_api.ref,
        )
        deployment.add_dependency(connect_route)
        deployment.add_dependency(disconnect_route)
        deployment.add_dependency(python_route)
        deployment.add_dependency(rust_route)
        deployment.add_dependency(verify_route)
        deployment.add_dependency(configure_route)

        stage = apigwv2.CfnStage(
            self, "WebSocketStage",
            api_id=ws_api.ref,
            stage_name="prod",
            deployment_id=deployment.ref,
        )

        # Grant API Gateway permission to invoke lambdas (scoped to this API)
        api_source_arn = f"arn:aws:execute-api:{self.region}:{self.account}:{ws_api.ref}/*"

        connect_handler.add_permission(
            "ApiGwInvoke",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=api_source_arn,
        )
        python_lambda.add_permission(
            "ApiGwInvoke",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=api_source_arn,
        )
        rust_lambda.add_permission(
            "ApiGwInvoke",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=api_source_arn,
        )
        verify_lambda.add_permission(
            "ApiGwInvoke",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=api_source_arn,
        )
        configure_lambda.add_permission(
            "ApiGwInvoke",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=api_source_arn,
        )

        # Grant lambdas permission to post messages back to WebSocket connections
        ws_management_arn = f"arn:aws:execute-api:{self.region}:{self.account}:{ws_api.ref}/prod/POST/@connections/*"
        python_lambda.add_to_role_policy(iam.PolicyStatement(
            actions=["execute-api:ManageConnections"],
            resources=[ws_management_arn],
        ))
        rust_lambda.add_to_role_policy(iam.PolicyStatement(
            actions=["execute-api:ManageConnections"],
            resources=[ws_management_arn],
        ))
        verify_lambda.add_to_role_policy(iam.PolicyStatement(
            actions=["execute-api:ManageConnections"],
            resources=[ws_management_arn],
        ))
        configure_lambda.add_to_role_policy(iam.PolicyStatement(
            actions=["execute-api:ManageConnections"],
            resources=[ws_management_arn],
        ))

        # Set WEBSOCKET_URL env var on lambdas (for posting back)
        ws_url = f"https://{ws_api.ref}.execute-api.{self.region}.amazonaws.com/prod"
        python_lambda.add_environment("WEBSOCKET_URL", ws_url)
        rust_lambda.add_environment("WEBSOCKET_URL", ws_url)
        verify_lambda.add_environment("WEBSOCKET_URL", ws_url)
        configure_lambda.add_environment("WEBSOCKET_URL", ws_url)

        CfnOutput(self, "WebSocketUrl",
                  value=f"wss://{ws_api.ref}.execute-api.{self.region}.amazonaws.com/prod")
        CfnOutput(self, "DataBucketName", value=data_bucket.bucket_name)
