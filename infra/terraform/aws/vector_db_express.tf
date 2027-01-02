# Fase 13.6: Aurora PostgreSQL con la configuración exprés, la única que admite una cuenta en plan
# Free (hasta 4 ACU y 1 GiB). El provider de AWS 6.75 no la expone y CloudFormation sí
# (`WithExpressConfiguration`): una pila de un solo recurso, con su plan y su destroy de Terraform.
#
# - Sin VPC: se entra por la pasarela de acceso a internet de Aurora (5432), sin security group ni
#   filtro por IP. Solo con IAM (token de 15 min), también el usuario maestro (`postgres`): no hay
#   contraseña ni secreto en Secrets Manager.
# - AWS fija la versión (la por defecto), el cifrado (clave de AWS) y el grupo de parámetros.
# - Crea también la instancia de escritura.
# - DeletionPolicy = Delete: por defecto CloudFormation deja una instantánea al borrar.

resource "aws_cloudformation_stack" "vector_db_express" {
  count      = local.vector_db_express
  name       = "${local.name}-vector-db"
  on_failure = "DELETE" # Si AWS lo rechaza, no queda una pila a medias.
  tags       = local.ephemeral_tags

  template_body = jsonencode({
    AWSTemplateFormatVersion = "2010-09-09"
    Description              = "Aurora PostgreSQL (express configuration) para PgRetrieval, fase 13.6."
    Resources = {
      Cluster = {
        Type                = "AWS::RDS::DBCluster"
        DeletionPolicy      = "Delete"
        UpdateReplacePolicy = "Delete"
        Properties = {
          DBClusterIdentifier      = "${local.name}-vector-db"
          Engine                   = "aurora-postgresql"
          WithExpressConfiguration = true
          ServerlessV2ScalingConfiguration = {
            MinCapacity           = 0
            MaxCapacity           = 2
            SecondsUntilAutoPause = 300
          }
        }
      }
    }
    Outputs = {
      Host       = { Value = { "Fn::GetAtt" = ["Cluster", "Endpoint.Address"] } }
      Port       = { Value = { "Fn::GetAtt" = ["Cluster", "Endpoint.Port"] } }
      ResourceId = { Value = { "Fn::GetAtt" = ["Cluster", "DBClusterResourceId"] } }
    }
  })

  timeouts {
    create = "30m"
    delete = "30m"
  }
}
